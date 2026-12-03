#!/usr/bin/env python
"""
Management command para importar Clientes do arquivo legado
para empresas específicas.

Uso na VPS:
    docker compose exec app python manage.py importar_clientes
    docker compose exec app python manage.py importar_clientes --empresas 9,8,7,6,5,4
    docker compose exec app python manage.py importar_clientes --arquivo /caminho/para/tbl_Clientes.txt
    docker compose exec app python manage.py importar_clientes --dry-run
"""
import os
import csv
import re
from datetime import datetime
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Empresa
from cadastros.models import Cadastro, CategoriaCliente


class Command(BaseCommand):
    help = 'Importa Clientes do arquivo legado para empresas específicas'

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
            help='Caminho do arquivo .txt (padrão: ProjetoRMEngenharia/tbl_Clientes.txt relativo ao projeto)'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simula a importação sem salvar no banco'
        )
        parser.add_argument(
            '--limpar',
            action='store_true',
            help='Remove clientes existentes das empresas antes de importar'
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
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
            arquivo_path = os.path.join(base_dir, '..', 'ProjetoRMEngenharia', 'tbl_Clientes.txt')
            arquivo_path = os.path.normpath(arquivo_path)

        if not os.path.exists(arquivo_path):
            raise CommandError(f'Arquivo não encontrado: {arquivo_path}')

        self.stdout.write(self.style.NOTICE('=' * 60))
        self.stdout.write(self.style.NOTICE('IMPORTAÇÃO DE CLIENTES'))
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
        clientes_data = self.ler_arquivo(arquivo_path)

        if not clientes_data:
            raise CommandError('Nenhum cliente válido encontrado no arquivo')

        self.stdout.write(f'\nTotal de clientes no arquivo: {len(clientes_data)}')

        # Limpar existentes se solicitado
        if limpar and not dry_run:
            self.limpar_existentes(empresas)

        # Importar
        self.importar_clientes(empresas, clientes_data, dry_run)

        self.stdout.write(self.style.NOTICE('\n' + '=' * 60))
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY-RUN CONCLUÍDO - Nenhuma alteração salva'))
        else:
            self.stdout.write(self.style.SUCCESS('IMPORTAÇÃO CONCLUÍDA COM SUCESSO!'))
        self.stdout.write(self.style.NOTICE('=' * 60))

    def limpar_doc(self, valor):
        """Remove formatação de CPF/CNPJ/CEP/Telefone"""
        if not valor:
            return ''
        # Remove tudo que não é dígito
        return re.sub(r'\D', '', valor)

    def parse_data(self, valor):
        """Parse data no formato DD/MM/YYYY ou DD/MM/YYYY HH:MM:SS"""
        if not valor:
            return None
        try:
            # Tenta formatos comuns
            for fmt in ('%d/%m/%Y %H:%M:%S', '%d/%m/%Y'):
                try:
                    return datetime.strptime(valor.strip(), fmt).date()
                except ValueError:
                    continue
        except Exception:
            pass
        return None

    def get_categoria(self, empresa, codigo_categoria):
        """Obtém ou cria categoria de cliente baseada no código"""
        if not codigo_categoria or codigo_categoria == '0':
            return None
        
        nome_cat = f'Categoria {codigo_categoria}'
        cat, _ = CategoriaCliente.objects.get_or_create(
            empresa=empresa,
            nome=nome_cat
        )
        return cat

    def ler_arquivo(self, arquivo_path):
        """Lê o arquivo CSV e retorna lista de dicionários com dados dos clientes"""
        clientes_data = []

        with open(arquivo_path, 'r', encoding='latin-1') as f:
            reader = csv.reader(f, delimiter=';', quotechar='"')
            header = next(reader)  # Pular cabeçalho
            
            for row_num, row in enumerate(reader, start=2):
                if len(row) < 56:  # mínimo esperado
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: ignorada (colunas insuficientes: {len(row)})'))
                    continue

                # Extrair campos (índices baseados no header)
                codcli = row[0].strip() if len(row) > 0 else ''
                ccTipCli = row[1].strip() if len(row) > 1 else ''
                ccVarCli = row[2].strip() if len(row) > 2 else ''
                ccNomCli = row[3].strip() if len(row) > 3 else ''
                ccNomFan = row[4].strip() if len(row) > 4 else ''
                ccEndereco = row[6].strip() if len(row) > 6 else ''
                ccBairro = row[7].strip() if len(row) > 7 else ''
                ccCidade = row[8].strip() if len(row) > 8 else ''
                ccEstado = row[11].strip() if len(row) > 11 else ''
                ccCep = row[12].strip() if len(row) > 12 else ''
                ccTelefone = row[13].strip() if len(row) > 13 else ''
                ccCelular = row[14].strip() if len(row) > 14 else ''
                ccCGC = row[16].strip() if len(row) > 16 else ''
                ccInsEst = row[17].strip() if len(row) > 17 else ''
                ccEmail = row[32].strip() if len(row) > 32 else ''
                ccCPF = row[43].strip() if len(row) > 43 else ''
                ccRG = row[44].strip() if len(row) > 44 else ''
                cdDatNasc = row[22].strip() if len(row) > 22 else ''
                cdDatCad = row[50].strip() if len(row) > 50 else ''
                ccInfCom = row[47].strip() if len(row) > 47 else ''
                ccAtivo = row[55].strip() if len(row) > 55 else ''
                ccCategoria = row[57].strip() if len(row) > 57 else ''

                if not codcli or not ccNomCli:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: CODCLI ou NOME vazio, ignorada'))
                    continue

                # Determinar tipo de pessoa
                tipo_pessoa = 'PJ' if ccTipCli == '2' else 'PF'

                # Documentos
                if tipo_pessoa == 'PJ':
                    cpf_cnpj = self.limpar_doc(ccCGC)
                    rg = ''
                    inscricao_estadual = self.limpar_doc(ccInsEst)
                    razao_social = ccNomFan if ccNomFan else ccNomCli
                else:
                    cpf_cnpj = self.limpar_doc(ccCPF)
                    rg = self.limpar_doc(ccRG)
                    inscricao_estadual = ''
                    razao_social = ''

                if not cpf_cnpj:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: CPF/CNPJ vazio para {ccNomCli}'))

                # Data nascimento
                data_nascimento = self.parse_data(cdDatNasc)

                # Observações combinando campos extras
                obs_parts = []
                if cdDatCad:
                    obs_parts.append(f'Data Cadastro: {cdDatCad}')
                if ccInfCom:
                    obs_parts.append(f'Info Complementar: {ccInfCom}')
                observacoes = ' | '.join(obs_parts)

                clientes_data.append({
                    'codcli': codcli,
                    'ccVarCli': ccVarCli,
                    'ccNomCli': ccNomCli,
                    'ccNomFan': ccNomFan,
                    'tipo_pessoa': tipo_pessoa,
                    'cpf_cnpj': cpf_cnpj,
                    'rg': rg,
                    'inscricao_estadual': inscricao_estadual,
                    'razao_social': razao_social,
                    'nome': ccNomCli,  # Para PF é nome completo, para PJ é nome fantasia
                    'endereco': ccEndereco,
                    'bairro': ccBairro,
                    'cidade': ccCidade,
                    'uf': ccEstado,
                    'cep': self.limpar_doc(ccCep),
                    'telefone_fixo': self.limpar_doc(ccTelefone),
                    'celular': self.limpar_doc(ccCelular),
                    'email': ccEmail if '@' in ccEmail else '',
                    'data_nascimento': data_nascimento,
                    'situacao': 'ATIVO' if ccAtivo == '1' else 'INATIVO',
                    'observacoes': observacoes,
                    'categoria_codigo': ccCategoria,
                    'row_num': row_num,
                })

        return clientes_data

    def limpar_existentes(self, empresas):
        """Remove clientes existentes das empresas"""
        self.stdout.write('\n--- Limpando clientes existentes ---')
        for emp_id, empresa in empresas.items():
            count = Cadastro.objects.filter(empresa=empresa, papel='CLI').count()
            Cadastro.objects.filter(empresa=empresa, papel='CLI').delete()
            self.stdout.write(f'  Empresa {emp_id} ({empresa.nome}): {count} clientes removidos')

    def importar_clientes(self, empresas, clientes_data, dry_run):
        """Importa os clientes para cada empresa"""
        self.stdout.write('\n--- Importando clientes ---')

        for emp_id, empresa in empresas.items():
            self.stdout.write(f'\n  Empresa {emp_id} ({empresa.nome}):')
            criados = 0
            atualizados = 0
            erros = 0
            pulados = 0

            for cliente_data in clientes_data:
                try:
                    cpf_cnpj = cliente_data['cpf_cnpj']
                    
                    if dry_run:
                        # No dry-run, apenas verifica se já existe
                        existe = Cadastro.objects.filter(
                            empresa=empresa, cpf_cnpj=cpf_cnpj
                        ).exists()
                        if existe:
                            self.stdout.write(f'    [EXISTE] {cpf_cnpj} - {cliente_data["nome"]}')
                            pulados += 1
                        else:
                            self.stdout.write(f'    [CRIARIA] {cpf_cnpj} - {cliente_data["nome"]}')
                            criados += 1
                    else:
                        with transaction.atomic():
                            # Buscar ou criar categoria
                            categoria = self.get_categoria(empresa, cliente_data['categoria_codigo'])
                            
                            cadastro, created = Cadastro.objects.update_or_create(
                                empresa=empresa,
                                cpf_cnpj=cpf_cnpj,
                                defaults={
                                    'papel': 'CLI',
                                    'categoria': categoria,
                                    'tipo_pessoa': cliente_data['tipo_pessoa'],
                                    'nome': cliente_data['nome'],
                                    'razao_social': cliente_data['razao_social'],
                                    'rg': cliente_data['rg'],
                                    'inscricao_estadual': cliente_data['inscricao_estadual'],
                                    'num_registro': int(cliente_data['codcli']) if cliente_data['codcli'].isdigit() else None,
                                    'data_nascimento': cliente_data['data_nascimento'],
                                    'email': cliente_data['email'],
                                    'celular': cliente_data['celular'],
                                    'telefone_fixo': cliente_data['telefone_fixo'],
                                    'endereco': cliente_data['endereco'],
                                    'bairro': cliente_data['bairro'],
                                    'cidade': cliente_data['cidade'],
                                    'uf': cliente_data['uf'],
                                    'cep': cliente_data['cep'],
                                    'situacao': cliente_data['situacao'],
                                    'observacoes': cliente_data['observacoes'],
                                }
                            )
                            if created:
                                criados += 1
                            else:
                                atualizados += 1

                except Exception as e:
                    erros += 1
                    self.stdout.write(
                        self.style.ERROR(f'    [ERRO] Linha {cliente_data["row_num"]} - {cliente_data["nome"]}: {e}')
                    )

            if not dry_run:
                self.stdout.write(f'    [OK] Criados: {criados}, Atualizados: {atualizados}, Erros: {erros}')
            else:
                self.stdout.write(f'    [OK] Seriam criados: {criados}, Pulados (existem): {pulados}, Erros: {erros}')