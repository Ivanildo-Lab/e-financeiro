#!/usr/bin/env python
"""
Management command para importar o Plano de Contas do arquivo legado
para empresas específicas.

Uso na VPS:
    docker compose exec app python manage.py importar_plano_contas
    docker compose exec app python manage.py importar_plano_contas --empresas 9,8,7,6,5,4
    docker compose exec app python manage.py importar_plano_contas --arquivo /caminho/para/arquivo.txt
    docker compose exec app python manage.py importar_plano_contas --dry-run
"""
import csv
import os
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Empresa
from financeiro.models import PlanoDeContas


class Command(BaseCommand):
    help = 'Importa Plano de Contas do arquivo legado para empresas específicas'

    def add_arguments(self, parser):
        parser.add_argument(
            '--empresas',
            type=str,
            default='9,8,7,6,5,4',
            help='IDs das empresas separados por vírgula (padrão: 9,8,7,6,5,4)'
        )
        parser.add_argument(
            '--arquivo',
            type=str,
            default=None,
            help='Caminho do arquivo .txt (padrão: ProjetoRMEngenharia/tbl_PlanoContas_Faz_RM.txt relativo ao projeto)'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simula a importação sem salvar no banco'
        )
        parser.add_argument(
            '--limpar',
            action='store_true',
            help='Remove plano de contas existente das empresas antes de importar'
        )

    def handle(self, *args, **options):
        empresa_ids_str = options['empresas']
        arquivo_path = options['arquivo']
        dry_run = options['dry_run']
        limpar = options['limpar']

        # Parse empresa IDs
        try:
            empresa_ids = [int(x.strip()) for x in empresa_ids_str.split(',') if x.strip()]
        except ValueError:
            raise CommandError('IDs de empresas inválidos. Use números separados por vírgula.')

        # Resolver caminho do arquivo
        if arquivo_path is None:
            # Tentar caminho relativo ao projeto
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
            arquivo_path = os.path.join(base_dir, '..', 'ProjetoRMEngenharia', 'tbl_PlanoContas_Faz_RM.txt')
            arquivo_path = os.path.normpath(arquivo_path)

        if not os.path.exists(arquivo_path):
            raise CommandError(f'Arquivo não encontrado: {arquivo_path}')

        self.stdout.write(self.style.NOTICE('=' * 60))
        self.stdout.write(self.style.NOTICE('IMPORTAÇÃO PLANO DE CONTAS - MÁSCARA 00.000.000'))
        self.stdout.write(self.style.NOTICE(f'Empresas: {empresa_ids}'))
        self.stdout.write(self.style.NOTICE(f'Arquivo: {arquivo_path}'))
        if dry_run:
            self.stdout.write(self.style.WARNING('MODO DRY-RUN: nada será salvo'))
        self.stdout.write(self.style.NOTICE('=' * 60))

        # Verificar empresas
        empresas = {}
        for emp_id in empresa_ids:
            try:
                empresa = Empresa.objects.get(id=emp_id)
                empresas[emp_id] = empresa
                self.stdout.write(f"  [OK] Empresa {emp_id}: {empresa.nome} (CNPJ: {empresa.cnpj})")
            except Empresa.DoesNotExist:
                raise CommandError(f'Empresa ID {emp_id} não encontrada')

        # Ler e processar arquivo
        contas_data = self.ler_arquivo(arquivo_path)

        if not contas_data:
            raise CommandError('Nenhuma conta válida encontrada no arquivo')

        self.stdout.write(f'\nTotal de contas no arquivo: {len(contas_data)}')

        # Limpar existentes se solicitado
        if limpar and not dry_run:
            self.limpar_existentes(empresas)

        # Importar
        self.importar_contas(empresas, contas_data, dry_run)

        self.stdout.write(self.style.NOTICE('\n' + '=' * 60))
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY-RUN CONCLUÍDO - Nenhuma alteração salva'))
        else:
            self.stdout.write(self.style.SUCCESS('IMPORTAÇÃO CONCLUÍDA COM SUCESSO!'))
        self.stdout.write(self.style.NOTICE('=' * 60))

    def converter_codigo(self, codigo_antigo):
        """Converte XX.XX.XXX para XX.XXX.XXX"""
        partes = codigo_antigo.split('.')
        if len(partes) != 3:
            return codigo_antigo
        p1 = partes[0].zfill(2)
        p2 = partes[1].zfill(3)
        p3 = partes[2].zfill(3)
        return f"{p1}.{p2}.{p3}"

    def ler_arquivo(self, arquivo_path):
        """Lê o arquivo CSV e retorna lista de dicionários com dados das contas"""
        contas_data = []
        visto_codigo_antigo = set()

        with open(arquivo_path, 'r', encoding='latin-1') as f:
            reader = csv.reader(f, delimiter=';')
            header = next(reader)  # Pular cabeçalho
            for row_num, row in enumerate(reader, start=2):
                if len(row) < 5:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: ignorada (colunas insuficientes)'))
                    continue

                cvCodPlano = row[0].strip()
                ccNomPlano = row[1].strip()
                ccFiltro = row[2].strip()
                ccAtivo = row[3].strip()
                ccCodigo_antigo = row[4].strip()

                if not ccCodigo_antigo:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: código vazio, ignorada'))
                    continue

                # Converter código
                ccCodigo_novo = self.converter_codigo(ccCodigo_antigo)

                # Tratar duplicatas - gerar código único para a segunda ocorrência
                if ccCodigo_antigo in visto_codigo_antigo:
                    # Encontrar próximo número disponível para o mesmo prefixo
                    partes_orig = ccCodigo_antigo.split('.')
                    prefixo = f"{partes_orig[0]}.{partes_orig[1]}"
                    # Pegar o terceiro grupo e incrementar
                    terceiro = int(partes_orig[2])
                    novo_codigo = None
                    for incremento in range(1, 100):
                        tentativa = f"{prefixo}.{terceiro + incremento:03d}"
                        tentativa_novo = self.converter_codigo(tentativa)
                        if tentativa_novo not in [c['codigo'] for c in contas_data]:
                            novo_codigo = tentativa_novo
                            break
                    
                    if novo_codigo:
                        ccCodigo_novo = novo_codigo
                        self.stdout.write(
                            self.style.WARNING(f'  [DUPLICATA] {ccCodigo_antigo} -> {ccCodigo_novo} | {ccNomPlano}')
                        )
                    else:
                        self.stdout.write(
                            self.style.ERROR(f'  [ERRO] Não foi possível gerar código único para {ccCodigo_antigo} | {ccNomPlano}')
                        )
                        continue
                else:
                    visto_codigo_antigo.add(ccCodigo_antigo)

                # Determinar tipo: 07 = Receita, 08 = Despesa
                tipo = 'R' if ccFiltro == '07' else 'D'

                # Contas com código terminando em 000 são cabeçalhos
                aceita_lancamentos = not ccCodigo_novo.endswith('000')

                contas_data.append({
                    'cvCodPlano': cvCodPlano,
                    'nome': ccNomPlano,
                    'tipo': tipo,
                    'codigo': ccCodigo_novo,
                    'aceita_lancamentos': aceita_lancamentos,
                    'ativo': ccAtivo == '1',
                    'codigo_antigo': ccCodigo_antigo,
                })

        return contas_data

    def limpar_existentes(self, empresas):
        """Remove plano de contas existente das empresas"""
        self.stdout.write('\n--- Limpando planos de contas existentes ---')
        for emp_id, empresa in empresas.items():
            count = PlanoDeContas.objects.filter(empresa=empresa).count()
            PlanoDeContas.objects.filter(empresa=empresa).delete()
            self.stdout.write(f'  Empresa {emp_id} ({empresa.nome}): {count} contas removidas')

    def importar_contas(self, empresas, contas_data, dry_run):
        """Importa as contas para cada empresa"""
        self.stdout.write('\n--- Importando plano de contas ---')

        for emp_id, empresa in empresas.items():
            self.stdout.write(f'\n  Empresa {emp_id} ({empresa.nome}):')
            criadas = 0
            atualizadas = 0
            erros = 0

            for conta_data in contas_data:
                try:
                    if dry_run:
                        # No dry-run, apenas verifica se já existe
                        existe = PlanoDeContas.objects.filter(
                            empresa=empresa, codigo=conta_data['codigo']
                        ).exists()
                        if existe:
                            self.stdout.write(f'    [EXISTE] {conta_data["codigo"]} - {conta_data["nome"]}')
                        else:
                            self.stdout.write(f'    [CRIARIA] {conta_data["codigo"]} - {conta_data["nome"]}')
                        criadas += 1
                    else:
                        with transaction.atomic():
                            conta, created = PlanoDeContas.objects.update_or_create(
                                empresa=empresa,
                                codigo=conta_data['codigo'],
                                defaults={
                                    'nome': conta_data['nome'],
                                    'tipo': conta_data['tipo'],
                                    'aceita_lancamentos': conta_data['aceita_lancamentos'],
                                }
                            )
                            if created:
                                criadas += 1
                            else:
                                atualizadas += 1

                except Exception as e:
                    erros += 1
                    self.stdout.write(
                        self.style.ERROR(f'    [ERRO] {conta_data["codigo"]} - {conta_data["nome"]}: {e}')
                    )

            if not dry_run:
                self.stdout.write(f'    ✓ Criadas: {criadas}, Atualizadas: {atualizadas}, Erros: {erros}')
            else:
                self.stdout.write(f'    [OK] Seriam processadas: {criadas}, Erros: {erros}')