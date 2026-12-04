#!/usr/bin/env python
"""
Management command para importar Caixas (contas bancárias/caixas físicos)
do arquivo legado para as empresas mapeadas no arquivo.

O arquivo tbl_Caixas.txt já contém a coluna 'Empresa' com o ID da empresa.

Uso na VPS:
    docker compose exec app python manage.py importar_caixas
    docker compose exec app python manage.py importar_caixas --arquivo /caminho/para/tbl_Caixas.txt
    docker compose exec app python manage.py importar_caixas --dry-run
"""
import os
import csv
from decimal import Decimal
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Empresa
from financeiro.models import Caixa


class Command(BaseCommand):
    help = 'Importa Caixas do arquivo legado (já mapeados por empresa no arquivo)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--arquivo',
            type=str,
            default=None,
            help='Caminho do arquivo .txt (padrão: ProjetoRMEngenharia/tbl_Caixas.txt relativo ao projeto)'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simula a importação sem salvar no banco'
        )
        parser.add_argument(
            '--limpar',
            action='store_true',
            help='Remove caixas existentes das empresas antes de importar'
        )

    def handle(self, *args, **options):
        arquivo_path = options['arquivo']
        dry_run = options['dry_run']
        limpar = options['limpar']

        # Resolver caminho do arquivo
        if arquivo_path is None:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
            arquivo_path = os.path.join(base_dir, '..', 'ProjetoRMEngenharia', 'tbl_Caixas.txt')
            arquivo_path = os.path.normpath(arquivo_path)

        if not os.path.exists(arquivo_path):
            raise CommandError(f'Arquivo não encontrado: {arquivo_path}')

        self.stdout.write(self.style.NOTICE('=' * 60))
        self.stdout.write(self.style.NOTICE('IMPORTAÇÃO DE CAIXAS (Contas Bancárias / Caixas Físicos)'))
        self.stdout.write(self.style.NOTICE(f'Arquivo: {arquivo_path}'))
        if dry_run:
            self.stdout.write(self.style.WARNING('MODO DRY-RUN: nada será salvo'))
        self.stdout.write(self.style.NOTICE('=' * 60))

        # Ler e processar arquivo
        caixas_data = self.ler_arquivo(arquivo_path)

        if not caixas_data:
            raise CommandError('Nenhum caixa válido encontrado no arquivo')

        self.stdout.write(f'\nTotal de caixas no arquivo: {len(caixas_data)}')

        # Agrupar por empresa
        empresas_caixas = {}
        for caixa_data in caixas_data:
            emp_id = caixa_data['empresa_id']
            if emp_id not in empresas_caixas:
                empresas_caixas[emp_id] = []
            empresas_caixas[emp_id].append(caixa_data)

        # Verificar se empresas existem
        empresas = {}
        for emp_id in empresas_caixas.keys():
            try:
                empresa = Empresa.objects.get(id=emp_id)
                empresas[emp_id] = empresa
                self.stdout.write(f"  [OK] Empresa {emp_id}: {empresa.nome} ({len(empresas_caixas[emp_id])} caixas)")
            except Empresa.DoesNotExist:
                raise CommandError(f'Empresa ID {emp_id} não encontrada no sistema')

        # Limpar existentes se solicitado
        if limpar and not dry_run:
            self.limpar_existentes(empresas)

        # Importar
        self.importar_caixas(empresas, empresas_caixas, dry_run)

        self.stdout.write(self.style.NOTICE('\n' + '=' * 60))
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY-RUN CONCLUÍDO - Nenhuma alteração salva'))
        else:
            self.stdout.write(self.style.SUCCESS('IMPORTAÇÃO CONCLUÍDA COM SUCESSO!'))
        self.stdout.write(self.style.NOTICE('=' * 60))

    def ler_arquivo(self, arquivo_path):
        """Lê o arquivo CSV e retorna lista de dicionários com dados dos caixas"""
        caixas_data = []

        with open(arquivo_path, 'r', encoding='latin-1') as f:
            reader = csv.reader(f, delimiter=';', quotechar='"')
            header = next(reader)
            
            for row_num, row in enumerate(reader, start=2):
                if len(row) < 6:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: ignorada (colunas insuficientes: {len(row)})'))
                    continue

                # Extrair campos (índices baseados no header)
                codcaixa = row[0].strip() if len(row) > 0 else ''
                ccVarCaixa = row[1].strip() if len(row) > 1 else ''
                ccDescricaoCaixa = row[2].strip() if len(row) > 2 else ''
                InfComplementares = row[3].strip() if len(row) > 3 else ''
                ccAtivo = row[4].strip() if len(row) > 4 else ''
                empresa_id_str = row[5].strip() if len(row) > 5 else ''

                if not codcaixa or not ccDescricaoCaixa or not empresa_id_str:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: CODCAIXA, DESCRIÇÃO ou EMPRESA vazio, ignorada'))
                    continue

                try:
                    empresa_id = int(empresa_id_str)
                except ValueError:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: EMPRESA inválido ({empresa_id_str}), ignorada'))
                    continue

                # Nome do caixa = descrição
                nome = ccDescricaoCaixa

                # Observações combinando campos extras
                obs_parts = []
                if ccVarCaixa:
                    obs_parts.append(f'Código Interno: {ccVarCaixa}')
                if InfComplementares:
                    obs_parts.append(f'Informações: {InfComplementares}')
                observacoes = ' | '.join(obs_parts)

                caixas_data.append({
                    'codcaixa': codcaixa,
                    'ccVarCaixa': ccVarCaixa,
                    'nome': nome,
                    'observacoes': observacoes,
                    'ativo': ccAtivo == '1',
                    'empresa_id': empresa_id,
                    'row_num': row_num,
                })

        return caixas_data

    def limpar_existentes(self, empresas):
        """Remove caixas existentes das empresas"""
        self.stdout.write('\n--- Limpando caixas existentes ---')
        for emp_id, empresa in empresas.items():
            count = Caixa.objects.filter(empresa=empresa).count()
            Caixa.objects.filter(empresa=empresa).delete()
            self.stdout.write(f'  Empresa {emp_id} ({empresa.nome}): {count} caixas removidos')

    def importar_caixas(self, empresas, empresas_caixas, dry_run):
        """Importa os caixas para cada empresa"""
        self.stdout.write('\n--- Importando caixas ---')

        for emp_id, empresa in empresas.items():
            caixas_lista = empresas_caixas[emp_id]
            self.stdout.write(f'\n  Empresa {emp_id} ({empresa.nome}):')
            criados = 0
            atualizados = 0
            erros = 0
            pulados = 0

            for caixa_data in caixas_lista:
                try:
                    nome = caixa_data['nome']
                    
                    if dry_run:
                        existe = Caixa.objects.filter(
                            empresa=empresa, nome=nome
                        ).exists()
                        if existe:
                            self.stdout.write(f'    [EXISTE] {nome}')
                            pulados += 1
                        else:
                            self.stdout.write(f'    [CRIARIA] {nome}')
                            criados += 1
                    else:
                        with transaction.atomic():
                            caixa, created = Caixa.objects.update_or_create(
                                empresa=empresa,
                                nome=nome,
                                defaults={
                                    'saldo_inicial': Decimal('0.00'),
                                }
                            )
                            if created:
                                criados += 1
                            else:
                                atualizados += 1

                except Exception as e:
                    erros += 1
                    self.stdout.write(
                        self.style.ERROR(f'    [ERRO] Linha {caixa_data["row_num"]} - {caixa_data["nome"]}: {e}')
                    )

            if not dry_run:
                self.stdout.write(f'    [OK] Criados: {criados}, Atualizados: {atualizados}, Erros: {erros}')
            else:
                self.stdout.write(f'    [OK] Seriam criados: {criados}, Pulados (existem): {pulados}, Erros: {erros}')
