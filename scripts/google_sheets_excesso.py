import logging
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, parse_qs

import pandas as pd
import gspread
from google.oauth2.service_account import Credentials

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly"
]

CAMINHO_CREDENCIAIS_PADRAO = Path("config/google_credentials.json")

# Mesmas colunas esperadas pelo processar_excesso.py
COLUNAS_ESPERADAS = ["sku", "caixa", "local", "produto", "marca", "quantidade"]


def extrair_sheet_id(url_ou_id: str) -> str:
    """
    Extrai o ID da planilha a partir de uma URL do Google Sheets ou ID direto.

    Exemplos de URL aceita:
    - https://docs.google.com/spreadsheets/d/ID_AQUI/edit#gid=0
    - https://docs.google.com/spreadsheets/d/ID_AQUI/
    """
    url_ou_id = str(url_ou_id).strip()

    if "docs.google.com" in url_ou_id:
        try:
            partes = url_ou_id.split("/d/")
            if len(partes) < 2:
                raise ValueError("URL inválida: não encontrei /d/ na URL.")

            sheet_id = partes[1].split("/")[0].strip()

            if not sheet_id:
                raise ValueError("Não foi possível extrair o ID da planilha da URL.")

            return sheet_id
        except Exception as e:
            raise ValueError(f"Erro ao extrair ID da planilha: {e}")

    return url_ou_id


def conectar_google_sheets(
    caminho_credenciais: Path = CAMINHO_CREDENCIAIS_PADRAO
) -> gspread.Client:
    """
    Autentica e retorna um cliente do gspread usando service account.
    """
    caminho = Path(caminho_credenciais)

    if not caminho.exists():
        raise FileNotFoundError(
            f"Arquivo de credenciais não encontrado: {caminho}. "
            "Coloque o JSON da conta de serviço em config/google_credentials.json"
        )

    creds = Credentials.from_service_account_file(str(caminho), scopes=SCOPES)
    client = gspread.authorize(creds)

    logger.info("Conexão com Google Sheets estabelecida com sucesso.")

    return client


def normalizar_nome_coluna(coluna: str) -> str:
    """
    Normaliza nome de coluna: remove acentos, espaços e lowercase.
    """
    import unicodedata

    coluna = str(coluna).strip()
    coluna = "".join(
        c for c in unicodedata.normalize("NFKD", coluna)
        if not unicodedata.combining(c)
    )
    coluna = coluna.lower().replace(" ", "_").replace("/", "_").replace("-", "_")

    return coluna


def ler_sheet_como_dataframe(
    client: gspread.Client,
    sheet_id: str,
    nome_aba: Optional[str] = None,
    linha_cabecalho: int = 5
) -> pd.DataFrame:
    """
    Lê uma aba do Google Sheets e retorna como DataFrame.

    A planilha de excesso tem cabeçalho real na linha 5 (igual ao processar_excesso.py).

    Parâmetros:
    - nome_aba: nome da aba (None = primeira aba)
    - linha_cabecalho: linha onde está o cabeçalho real (base 1)
    """
    planilha = client.open_by_key(sheet_id)

    if nome_aba:
        ws = planilha.worksheet(nome_aba)
    else:
        ws = planilha.get_worksheet(0)

    logger.info(f"Lendo aba: '{ws.title}'")

    todos_valores = ws.get_all_values()

    if not todos_valores:
        raise ValueError("A planilha está vazia.")

    # Linha de cabeçalho real (índice base 0 = linha_cabecalho - 1)
    idx_cabecalho = linha_cabecalho - 1

    if idx_cabecalho >= len(todos_valores):
        raise ValueError(
            f"A planilha tem apenas {len(todos_valores)} linhas, "
            f"mas o cabeçalho esperado está na linha {linha_cabecalho}."
        )

    cabecalho = todos_valores[idx_cabecalho]
    dados = todos_valores[idx_cabecalho + 1:]

    df = pd.DataFrame(dados, columns=cabecalho)

    # Remove linhas e colunas completamente vazias
    df = df.replace("", pd.NA)
    df = df.dropna(how="all")
    df = df.dropna(axis=1, how="all")
    df = df.fillna("")

    # Normaliza nomes das colunas
    df.columns = [normalizar_nome_coluna(col) for col in df.columns]

    logger.info(f"Colunas encontradas: {list(df.columns)}")
    logger.info(f"Linhas lidas antes do tratamento: {len(df)}")

    return df


def normalizar_sku(valor) -> str:
    """
    Normaliza SKU (igual ao processar_excesso.py).
    """
    if valor is None:
        return ""

    sku = str(valor).strip()
    sku = sku.replace("\n", "").replace("\r", "").replace("\t", "").replace(" ", "")

    if sku.endswith(".0"):
        sku = sku[:-2]

    return sku


def normalizar_quantidade(valor) -> int:
    """
    Converte quantidade para inteiro de forma segura.

    Trata separadores de milhar:
    - "1,350" → 1350  (vírgula como milhar, formato inglês/sheets)
    - "1.350" → 1350  (ponto como milhar, formato BR)
    - "1350"  → 1350  (sem separador)
    """
    if valor is None:
        return 0

    try:
        texto = str(valor).strip()

        if texto == "":
            return 0

        tem_virgula = "," in texto
        tem_ponto = "." in texto

        if tem_virgula and tem_ponto:
            # Ex: "1.350,00" (BR) ou "1,350.00" (EN)
            if texto.index(",") < texto.index("."):
                # Formato BR: "1.350,00" → remove ponto, troca vírgula por ponto
                texto = texto.replace(".", "").replace(",", ".")
            else:
                # Formato EN: "1,350.00" → remove vírgula
                texto = texto.replace(",", "")

        elif tem_virgula:
            # Só tem vírgula — pode ser milhar ("1,350") ou decimal ("1,5")
            partes = texto.split(",")
            if len(partes) == 2 and len(partes[1]) == 3 and partes[1].isdigit():
                # "1,350" → milhar → remove vírgula
                texto = texto.replace(",", "")
            else:
                # "1,5" → decimal → troca por ponto
                texto = texto.replace(",", ".")

        elif tem_ponto:
            # Só tem ponto — pode ser milhar ("1.350") ou decimal ("1.5")
            partes = texto.split(".")
            if len(partes) == 2 and len(partes[1]) == 3 and partes[1].isdigit():
                # "1.350" → milhar → remove ponto
                texto = texto.replace(".", "")
            # Senão deixa como está (decimal)

        return int(float(texto))

    except Exception:
        return 0


def tratar_base_excesso(df: pd.DataFrame) -> pd.DataFrame:
    """
    Limpa e padroniza a base de excesso vinda do Google Sheets.
    Mesma lógica do processar_excesso.py para garantir compatibilidade.
    """
    faltantes = [col for col in COLUNAS_ESPERADAS if col not in df.columns]

    if faltantes:
        raise ValueError(
            f"Planilha de excesso sem colunas obrigatórias: {faltantes}. "
            f"Colunas encontradas: {list(df.columns)}"
        )

    df = df.copy()

    df["sku"] = df["sku"].apply(normalizar_sku)
    df["caixa"] = df["caixa"].astype(str).str.strip()
    df["local"] = df["local"].astype(str).str.strip()
    df["produto"] = df["produto"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()
    df["quantidade"] = df["quantidade"].apply(normalizar_quantidade)

    # Remove linhas sem SKU ou sem quantidade positiva
    df = df[df["sku"] != ""].copy()
    df = df[df["quantidade"] > 0].copy()

    return df.reset_index(drop=True)


def juntar_valores_unicos(valores: pd.Series) -> str:
    """
    Junta valores únicos separados por vírgula.
    """
    unicos = valores.dropna().astype(str).str.strip()
    unicos = [v for v in unicos if v and v.lower() != "nan"]
    return ", ".join(sorted(set(unicos)))


def consolidar_excesso_por_sku(df: pd.DataFrame) -> pd.DataFrame:
    """
    Agrupa o excesso por SKU.
    """
    if df.empty:
        return pd.DataFrame(columns=[
            "cod", "contado_excesso", "caixas_excesso",
            "locais_excesso", "produto_excesso", "marca_excesso"
        ])

    agrupado = (
        df.groupby("sku", as_index=False)
        .agg(
            contado_excesso=("quantidade", "sum"),
            caixas_excesso=("caixa", juntar_valores_unicos),
            locais_excesso=("local", juntar_valores_unicos),
            produto_excesso=("produto", lambda x: next(
                (v for v in x.astype(str).str.strip() if v), ""
            )),
            marca_excesso=("marca", lambda x: next(
                (v for v in x.astype(str).str.strip() if v), ""
            ))
        )
    )

    agrupado = agrupado.rename(columns={"sku": "cod"})
    agrupado["cod"] = agrupado["cod"].apply(normalizar_sku)
    agrupado["contado_excesso"] = (
        pd.to_numeric(agrupado["contado_excesso"], errors="coerce")
        .fillna(0)
        .astype(int)
    )

    return agrupado.sort_values("cod").reset_index(drop=True)


def carregar_excesso_google_sheets(
    url_ou_id: str,
    nome_aba: Optional[str] = None,
    linha_cabecalho: int = 5,
    caminho_credenciais: Path = CAMINHO_CREDENCIAIS_PADRAO
) -> pd.DataFrame:
    """
    Função principal: lê a planilha de excesso do Google Sheets
    e retorna DataFrame consolidado por SKU.

    Retorno:
    - cod
    - contado_excesso
    - caixas_excesso
    - locais_excesso
    - produto_excesso
    - marca_excesso
    """
    sheet_id = extrair_sheet_id(url_ou_id)

    logger.info(f"Conectando ao Google Sheets | ID: {sheet_id}")

    client = conectar_google_sheets(caminho_credenciais)

    df_bruto = ler_sheet_como_dataframe(
        client=client,
        sheet_id=sheet_id,
        nome_aba=nome_aba,
        linha_cabecalho=linha_cabecalho
    )

    df_tratado = tratar_base_excesso(df_bruto)
    df_consolidado = consolidar_excesso_por_sku(df_tratado)

    logger.info(f"Excesso carregado do Google Sheets | SKUs: {len(df_consolidado)}")

    return df_consolidado


def listar_abas(
    url_ou_id: str,
    caminho_credenciais: Path = CAMINHO_CREDENCIAIS_PADRAO
) -> list:
    """
    Lista as abas disponíveis na planilha.
    Útil para deixar o usuário escolher qual aba carregar.
    """
    sheet_id = extrair_sheet_id(url_ou_id)
    client = conectar_google_sheets(caminho_credenciais)
    planilha = client.open_by_key(sheet_id)

    return [ws.title for ws in planilha.worksheets()]


if __name__ == "__main__":
    """
    Teste manual.
    """
    import sys

    if len(sys.argv) < 2:
        print("Uso: python scripts/google_sheets_excesso.py <URL_OU_ID_DA_PLANILHA>")
        sys.exit(1)

    url_teste = sys.argv[1]

    try:
        df = carregar_excesso_google_sheets(url_ou_id=url_teste)
        print("✅ Excesso carregado com sucesso.")
        print(f"Total de SKUs: {len(df)}")
        print(df.head(10).to_string(index=False))
    except Exception as e:
        print(f"❌ Erro: {e}")