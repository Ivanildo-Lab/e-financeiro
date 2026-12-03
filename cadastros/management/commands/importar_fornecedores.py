#!/usr/bin/env python
"""
Management command para importar Fornecedores do arquivo legado
para empresas específicas.

Uso na VPS:
    docker compose exec app python manage.py importar_fornecedores
    docker compose exec app python manage.py importar_fornecedores --empresas 9,8,7,6,5,4
    docker compose exec app python manage.py importar_fornecedores --arquivo /caminho/para/tbl_Fornecedores.txt
    docker compose exec app python manage.py importar_fornecedores --dry-run
"""
import os
import csv
import re
from datetime import datetime
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Empresa
from cadastros.models import Cadastro


class Command(BaseCommand):
    help = 'Importa Fornecedores do arquivo legado para empresas específicas'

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
            help='Caminho do arquivo .txt (padrão: ProjetoRMEngenharia/tbl_Fornecedores.txt relativo ao projeto)'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simula a importação sem salvar no banco'
        )
        parser.add_argument(
            '--limpar',
            action='store_true',
            help='Remove fornecedores existentes das empresas antes de importar'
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
            arquivo_path = os.path.join(base_dir, '..', 'ProjetoRMEngenharia', 'tbl_Fornecedores.txt')
            arquivo_path = os.path.normpath(arquivo_path)

        if not os.path.exists(arquivo_path):
            raise CommandError(f'Arquivo não encontrado: {arquivo_path}')

        self.stdout.write(self.style.NOTICE('=' * 60))
        self.stdout.write(self.style.NOTICE('IMPORTAÇÃO DE FORNECEDORES'))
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
        fornecedores_data = self.ler_arquivo(arquivo_path)

        if not fornecedores_data:
            raise CommandError('Nenhum fornecedor válido encontrado no arquivo')

        self.stdout.write(f'\nTotal de fornecedores no arquivo: {len(fornecedores_data)}')

        # Limpar existentes se solicitado
        if limpar and not dry_run:
            self.limpar_existentes(empresas)

        # Importar
        self.importar_fornecedores(empresas, fornecedores_data, dry_run)

        self.stdout.write(self.style.NOTICE('\n' + '=' * 60))
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY-RUN CONCLUÍDO - Nenhuma alteração salva'))
        else:
            self.stdout.write(self.style.SUCCESS('IMPORTAÇÃO CONCLUÍDA COM SUCESSO!'))
        self.stdout.write(self.style.NOTICE('=' * 60))

    def limpar_doc(self, valor):
        """Remove formatação de CNPJ/CPF/CEP/Telefone"""
        if not valor:
            return ''
        return re.sub(r'\D', '', valor)

    def parse_data(self, valor):
        """Parse data no formato DD/MM/YYYY ou DD/MM/YYYY HH:MM:SS"""
        if not valor:
            return None
        try:
            for fmt in ('%d/%m/%Y %H:%M:%S', '%d/%m/%Y'):
                try:
                    return datetime.strptime(valor.strip(), fmt).date()
                except ValueError:
                    continue
        except Exception:
            pass
        return None

    def ler_arquivo(self, arquivo_path):
        """Lê o arquivo CSV e retorna lista de dicionários com dados dos fornecedores"""
        fornecedores_data = []

        with open(arquivo_path, 'r', encoding='latin-1') as f:
            reader = csv.reader(f, delimiter=';', quotechar='"')
            header = next(reader)
            
            for row_num, row in enumerate(reader, start=2):
                if len(row) < 22:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: ignorada (colunas insuficientes: {len(row)})'))
                    continue

                # Extrair campos (índices baseados no header)
                codfor = row[0].strip() if len(row) > 0 else ''
                ccTipFor = row[1].strip() if len(row) > 1 else ''
                ccVarFor = row[2].strip() if len(row) > 2 else ''
                ccNomFor = row[3].strip() if len(row) > 3 else ''
                ccNomFan = row[4].strip() if len(row) > 4 else ''
                ccNomCon = row[5].strip() if len(row) > 5 else ''
                ccEndereco = row[6].strip() if len(row) > 6 else ''
                ccNumero = row[7].strip() if len(row) > 7 else ''
                ccBairro = row[8].strip() if len(row) > 8 else ''
                ccCidade = row[9].strip() if len(row) > 9 else ''
                ccEstado = row[11].strip() if len(row) > 11 else ''
                ccCep = row[12].strip() if len(row) > 12 else ''
                ccTelefone = row[13].strip() if len(row) > 13 else ''
                ccFax = row[14].strip() if len(row) > 14 else ''
                ccCGC = row[15].strip() if len(row) > 15 else ''
                ccCPF = row[16].strip() if len(row) > 16 else ''
                ccInsEst = row[17].strip() if len(row) > 17 else ''
                ccEmail = row[18].strip() if len(row) > 18 else ''
                cdDatUlCom = row[19].strip() if len(row) > 19 else ''
                cdDatCad = row[20].strip() if len(row) > 20 else ''
                ccAtivo = row[21].strip() if len(row) > 21 else ''
                ccInfAdicionais = row[22].strip() if len(row) > 22 else ''

                if not codfor or not ccNomFor:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: CODFOR ou NOME vazio, ignorada'))
                    continue

                # Determinar tipo de pessoa (parece ser tudo PJ = 2)
                tipo_pessoa = 'PJ' if ccTipFor == '2' else 'PF'

                # Documentos
                if tipo_pessoa == 'PJ':
                    cpf_cnpj = self.limpar_doc(ccCGC)
                    rg = ''
                    inscricao_estadual = self.limpar_doc(ccInsEst)
                    razao_social = ccNomFan if ccNomFan else ccNomFor
                else:
                    cpf_cnpj = self.limpar_doc(ccCPF)
                    rg = ''
                    inscricao_estadual = ''
                    razao_social = ''

                # Tratar CNPJ/CPF vazio - gerar placeholder único para evitar conflito na constraint unique
                sem_doc_counter = 0
                if not cpf_cnpj:
                    self.stdout.write(self.style.WARNING(f'  Linha {row_num}: CNPJ/CPF vazio para {ccNomFor} - será usado placeholder'))
                    # O placeholder será gerado na importação por empresa
                    cpf_cnpj = 'SEM_CNPJ_PENDENTE'

                # Endereço completo
                endereco_completo = ccEndereco
                if ccNumero and ccNumero != 'S/N':
                    endereco_completo += f', {ccNumero}'

                # Observações combinando campos extras
                obs_parts = []
                if ccNomCon:
                    obs_parts.append(f'Contato: {ccNomCon}')
                if cdDatCad:
                    obs_parts.append(f'Data Cadastro: {cdDatCad}')
                if cdDatUlCom:
                    obs_parts.append(f'Última Compra: {cdDatUlCom}')
                if ccInfAdicionais:
                    obs_parts.append(f'Info Adicional: {ccInfAdicionais}')
                observacoes = ' | '.join(obs_parts)

                fornecedores_data.append({
                    'codfor': codfor,
                    'ccVarFor': ccVarFor,
                    'ccNomFor': ccNomFor,
                    'ccNomFan': ccNomFan,
                    'ccNomCon': ccNomCon,
                    'tipo_pessoa': tipo_pessoa,
                    'cpf_cnpj': cpf_cnpj,
                    'rg': rg,
                    'inscricao_estadual': inscricao_estadual,
                    'razao_social': razao_social,
                    'nome': ccNomFan if ccNomFan else ccNomFor,  # Nome fantasia para exibição
                    'endereco': endereco_completo,
                    'bairro': ccBairro,
                    'cidade': ccCidade,
                    'uf': ccEstado,
                    'cep': self.limpar_doc(ccCep),
                    'telefone_fixo': self.limpar_doc(ccTelefone),
                    'celular': '',  # não tem campo celular no fornecedor
                    'email': ccEmail if '@' in ccEmail else '',
                    'data_nascimento': None,
                    'situacao': 'ATIVO' if ccAtivo == '1' else 'INATIVO',
                    'observacoes': observacoes,
                    'row_num': row_num,
                })

        return fornecedores_data

    def limpar_existentes(self, empresas):
        """Remove fornecedores existentes das empresas"""
        self.stdout.write('\n--- Limpando fornecedores existentes ---')
        for emp_id, empresa in empresas.items():
            count = Cadastro.objects.filter(empresa=empresa, papel='FOR').count()
            Cadastro.objects.filter(empresa=empresa, papel='FOR').delete()
            self.stdout.write(f'  Empresa {emp_id} ({empresa.nome}): {count} fornecedores removidos')

    def importar_fornecedores(self, empresas, fornecedores_data, dry_run):
        """Importa os fornecedores para cada empresa"""
        self.stdout.write('\n--- Importando fornecedores ---')

        for emp_id, empresa in empresas.items():
            self.stdout.write(f'\n  Empresa {emp_id} ({empresa.nome}):')
            criados = 0
            atualizados = 0
            erros = 0
            pulados = 0
            sem_doc_counter = 0  # Contador para placeholders únicos por empresa

            for forn_data in fornecedores_data:
                try:
                    cpf_cnpj = forn_data['cpf_cnpj']
                    
                    # Gerar placeholder único para CNPJ/CPF vazio
                    if cpf_cnpj == 'SEM_CNPJ_PENDENTE':
                        sem_doc_counter += 1
                        cpf_cnpj = f'SEM_CNPJ_{sem_doc_counter:03d}'
                    
                    if dry_run:
                        existe = Cadastro.objects.filter(
                            empresa=empresa, cpf_cnpj=cpf_cnpj
                        ).exists()
                        if existe:
                            self.stdout.write(f'    [EXISTE] {cpf_cnpj} - {forn_data["nome"]}')
                            pulados += 1
                        else:
                            self.stdout.write(f'    [CRIARIA] {cpf_cnpj} - {forn_data["nome"]}')
                            criados += 1
                    else:
                        with transaction.atomic():
                            cadastro, created = Cadastro.objects.update_or_create(
                                empresa=empresa,
                                cpf_cnpj=cpf_cnpj,
                                defaults={
                                    'papel': 'FOR',
                                    'tipo_pessoa': forn_data['tipo_pessoa'],
                                    'nome': forn_data['nome'],
                                    'razao_social': forn_data['razao_social'],
                                    'rg': forn_data['rg'],
                                    'inscricao_estadual': forn_data['inscricao_estadual'],
                                    'num_registro': int(forn_data['codfor']) if forn_data['codfor'].isdigit() else None,
                                    'data_nascimento': forn_data['data_nascimento'],
                                    'email': forn_data['email'],
                                    'celular': forn_data['celular'],
                                    'telefone_fixo': forn_data['telefone_fixo'],
                                    'endereco': forn_data['endereco'],
                                    'bairro': forn_data['bairro'],
                                    'cidade': forn_data['cidade'],
                                    'uf': forn_data['uf'],
                                    'cep': forn_data['cep'],
                                    'situacao': forn_data['situacao'],
                                    'observacoes': forn_data['observacoes'],
                                }
                            )
                            if created:
                                criados += 1
                            else:
                                atualizados += 1

                except Exception as e:
                    erros += 1
                    self.stdout.write(
                        self.style.ERROR(f'    [ERRO] Linha {forn_data["row_num"]} - {forn_data["nome"]}: {e}')
                    )

            if not dry_run:
                self.stdout.write(f'    [OK] Criados: {criados}, Atualizados: {atualizados}, Erros: {erros}')
            else:
                self.stdout.write(f'    [OK] Seriam criados: {criados}, Pulados (existem): {pulados}, Erros: {erros}')
