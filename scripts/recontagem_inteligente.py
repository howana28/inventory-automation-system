import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from scripts.utils_contagem import (
    normalizar_localizacao_para_arquivo,
    to_int_safe,
    calcular_diferenca
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


DIRETORIO_SAIDA_PADRAO = Path("output")
DIRETORIO_CONTAGENS_PADRAO = Path("data/processado/contagens_local")


# -----------------------------------------------------------------------------
# LEITURA E CLASSIFICAÇÃO
# -----------------------------------------------------------------------------
def carregar_json_contagem(caminho_json: Path) -> Dict[str, Any]:
    """
    Carrega um JSON de contagem por localização.
    """
    caminho_json = Path(caminho_json)

    if not caminho_json.exists():
        raise FileNotFoundError(f"Arquivo JSON de contagem não encontrado: {caminho_json}")

    with open(caminho_json, "r", encoding="utf-8") as f:
        dados = json.load(f)

    if "localizacao" not in dados:
        raise ValueError("JSON de contagem inválido: campo 'localizacao' não encontrado.")

    if "itens" not in dados:
        raise ValueError("JSON de contagem inválido: campo 'itens' não encontrado.")

    return dados


def classificar_criticidade_recontagem(sistema: int, contado: int) -> str:
    """
    Classifica criticidade da recontagem.

    Regras:
    - OK: diferença = 0
    - CRITICO: sistema = 0 e contado > 0
    - ALTO: diferença absoluta > 5
    - MÉDIO: diferença absoluta <= 5
    """
    sistema = to_int_safe(sistema)
    contado = to_int_safe(contado)
    diferenca = contado - sistema

    if diferenca == 0:
        return "OK"

    if sistema == 0 and contado > 0:
        return "CRITICO"

    if abs(diferenca) > 5:
        return "ALTO"

    return "MÉDIO"


def itens_json_para_dataframe(dados_json: Dict[str, Any]) -> pd.DataFrame:
    """
    Converte os itens do JSON de contagem em DataFrame padronizado.
    """
    itens = dados_json.get("itens", [])

    if not itens:
        return pd.DataFrame(columns=[
            "cod",
            "descricao",
            "localizacao",
            "ean",
            "marca",
            "sistema",
            "contado",
            "diferenca",
            "status",
            "criticidade"
        ])

    registros = []

    for item in itens:
        sistema = to_int_safe(
            item.get("sistema", item.get("estoque_sistema", 0))
        )
        contado = to_int_safe(item.get("contado", 0))
        diferenca = calcular_diferenca(contado, sistema)

        criticidade = classificar_criticidade_recontagem(
            sistema=sistema,
            contado=contado
        )

        status = "OK" if diferenca == 0 else "DIVERGENTE"

        registros.append({
            "cod": str(item.get("cod", "")).strip(),
            "descricao": str(item.get("descricao", "")).strip(),
            "localizacao": str(item.get("localizacao", dados_json.get("localizacao", ""))).strip(),
            "ean": str(item.get("ean", "")).strip(),
            "marca": str(item.get("marca", "")).strip(),
            "sistema": sistema,
            "contado": contado,
            "diferenca": diferenca,
            "status": status,
            "criticidade": criticidade
        })

    df = pd.DataFrame(registros)

    return df


def preparar_dataframe_recontagem(df_itens: pd.DataFrame) -> pd.DataFrame:
    """
    Filtra somente divergentes e prepara o DataFrame da recontagem.

    A recontagem mostra informação suficiente para auditoria,
    mas deixa campos vazios para a segunda contagem.
    """
    if df_itens.empty:
        return pd.DataFrame(columns=[
            "prioridade",
            "cod",
            "descricao",
            "localizacao",
            "ean",
            "marca",
            "sistema",
            "contado_inicial",
            "diferenca",
            "criticidade",
            "recontagem",
            "validade",
            "valida"
        ])

    df = df_itens.copy()

    df = df[df["diferenca"] != 0].copy()

    if df.empty:
        return pd.DataFrame(columns=[
            "prioridade",
            "cod",
            "descricao",
            "localizacao",
            "ean",
            "marca",
            "sistema",
            "contado_inicial",
            "diferenca",
            "criticidade",
            "recontagem",
            "validade",
            "valida"
        ])

    ordem_criticidade = {
        "CRITICO": 1,
        "ALTO": 2,
        "MÉDIO": 3,
        "MEDIO": 3,
        "OK": 4
    }

    df["prioridade"] = df["criticidade"].map(ordem_criticidade).fillna(99).astype(int)
    df["diferenca_abs"] = df["diferenca"].abs()

    df = df.sort_values(
        by=["prioridade", "diferenca_abs", "cod"],
        ascending=[True, False, True]
    ).reset_index(drop=True)

    df_saida = pd.DataFrame({
        "prioridade": df["prioridade"],
        "cod": df["cod"],
        "descricao": df["descricao"],
        "localizacao": df["localizacao"],
        "ean": df["ean"],
        "marca": df["marca"],
        "sistema": df["sistema"],
        "contado_inicial": df["contado"],
        "diferenca": df["diferenca"],
        "criticidade": df["criticidade"],
        "recontagem": "",
        "validade": "",
        "valida": ""
    })

    return df_saida


def preparar_dataframe_nao_esperados(dados_json: Dict[str, Any]) -> pd.DataFrame:
    """
    Prepara DataFrame com produtos/códigos não esperados na localização.
    """
    nao_esperados = dados_json.get("nao_esperados", [])

    if not nao_esperados:
        return pd.DataFrame(columns=[
            "timestamp",
            "codigo_bip",
            "codigo_normalizado",
            "localizacao",
            "motivo"
        ])

    return pd.DataFrame(nao_esperados)


# -----------------------------------------------------------------------------
# ESTILO EXCEL
# -----------------------------------------------------------------------------
def aplicar_bordas(ws, min_row: int, max_row: int, min_col: int, max_col: int) -> None:
    """
    Aplica bordas finas em uma região.
    """
    thin = Side(style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for row in ws.iter_rows(
        min_row=min_row,
        max_row=max_row,
        min_col=min_col,
        max_col=max_col
    ):
        for cell in row:
            cell.border = border


def ajustar_largura_colunas(ws) -> None:
    """
    Ajusta largura das colunas com base em um padrão simples.
    """
    larguras = {
        "A": 10,   # prioridade
        "B": 14,   # cod
        "C": 45,   # descricao
        "D": 18,   # localizacao
        "E": 18,   # ean
        "F": 18,   # marca
        "G": 12,   # sistema
        "H": 16,   # contado inicial
        "I": 12,   # diferenca
        "J": 14,   # criticidade
        "K": 14,   # recontagem
        "L": 14,   # validade
        "M": 12    # valida
    }

    for coluna, largura in larguras.items():
        ws.column_dimensions[coluna].width = largura


def estilizar_aba_recontagem(ws, total_linhas: int, total_colunas: int) -> None:
    """
    Estiliza aba principal de recontagem.
    """
    roxo = "7030A0"
    branco = "FFFFFF"
    cinza = "E7E6E6"

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_colunas)
    ws["A1"] = f"RECONTAGEM INTELIGENTE - {datetime.today().strftime('%d-%m-%Y')}"
    ws["A1"].fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
    ws["A1"].font = Font(color=branco, bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")

    # Cabeçalho real na linha 2
    for cell in ws[2]:
        cell.fill = PatternFill(fill_type="solid", start_color=roxo, end_color=roxo)
        cell.font = Font(color=branco, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # Campos operacionais de preenchimento
    if total_linhas >= 3:
        for row in ws.iter_rows(min_row=3, max_row=total_linhas, min_col=11, max_col=13):
            for cell in row:
                cell.fill = PatternFill(fill_type="solid", start_color=cinza, end_color=cinza)
                cell.alignment = Alignment(horizontal="center", vertical="center")

    # Cores por criticidade
    cores = {
        "CRITICO": "F4CCCC",
        "ALTO": "FCE5CD",
        "MÉDIO": "FFF2CC",
        "MEDIO": "FFF2CC",
        "OK": "D9EAD3"
    }

    if total_linhas >= 3:
        for row_idx in range(3, total_linhas + 1):
            criticidade = ws.cell(row=row_idx, column=10).value
            cor = cores.get(str(criticidade).upper(), None)

            if cor:
                for col_idx in range(1, total_colunas + 1):
                    ws.cell(row=row_idx, column=col_idx).fill = PatternFill(
                        fill_type="solid",
                        start_color=cor,
                        end_color=cor
                    )

                # Reaplica cinza nas colunas de preenchimento
                for col_idx in range(11, 14):
                    ws.cell(row=row_idx, column=col_idx).fill = PatternFill(
                        fill_type="solid",
                        start_color=cinza,
                        end_color=cinza
                    )

    for row in ws.iter_rows(min_row=1, max_row=total_linhas, min_col=1, max_col=total_colunas):
        for cell in row:
            cell.alignment = Alignment(vertical="center")

    ws.row_dimensions[1].height = 25
    ws.row_dimensions[2].height = 22
    ws.freeze_panes = "A3"

    ajustar_largura_colunas(ws)
    aplicar_bordas(ws, min_row=2, max_row=max(total_linhas, 2), min_col=1, max_col=total_colunas)


def estilizar_aba_simples(ws, total_linhas: int, total_colunas: int) -> None:
    """
    Estiliza abas auxiliares.
    """
    azul = "1F4E78"
    branco = "FFFFFF"

    for cell in ws[1]:
        cell.fill = PatternFill(fill_type="solid", start_color=azul, end_color=azul)
        cell.font = Font(color=branco, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for col_idx in range(1, total_colunas + 1):
        coluna = get_column_letter(col_idx)
        ws.column_dimensions[coluna].width = 22

    ws.freeze_panes = "A2"
    aplicar_bordas(ws, min_row=1, max_row=max(total_linhas, 1), min_col=1, max_col=total_colunas)


# -----------------------------------------------------------------------------
# GERAÇÃO DO ARQUIVO
# -----------------------------------------------------------------------------
def montar_resumo_recontagem(
    dados_json: Dict[str, Any],
    df_itens: pd.DataFrame,
    df_recontagem: pd.DataFrame,
    df_nao_esperados: pd.DataFrame
) -> pd.DataFrame:
    """
    Monta uma aba de resumo da recontagem.
    """
    localizacao = dados_json.get("localizacao", "")

    total_itens = int(len(df_itens))
    total_divergentes = int(len(df_recontagem))
    total_ok = int((df_itens["diferenca"] == 0).sum()) if not df_itens.empty else 0

    criticos = int((df_recontagem["criticidade"] == "CRITICO").sum()) if not df_recontagem.empty else 0
    altos = int((df_recontagem["criticidade"] == "ALTO").sum()) if not df_recontagem.empty else 0
    medios = int(df_recontagem["criticidade"].isin(["MÉDIO", "MEDIO"]).sum()) if not df_recontagem.empty else 0

    registros = [
        {"indicador": "localizacao", "valor": localizacao},
        {"indicador": "gerado_em", "valor": datetime.now().isoformat(timespec="seconds")},
        {"indicador": "total_itens_esperados", "valor": total_itens},
        {"indicador": "itens_ok", "valor": total_ok},
        {"indicador": "itens_divergentes_para_recontagem", "valor": total_divergentes},
        {"indicador": "criticos", "valor": criticos},
        {"indicador": "altos", "valor": altos},
        {"indicador": "medios", "valor": medios},
        {"indicador": "produtos_nao_esperados", "valor": int(len(df_nao_esperados))}
    ]

    return pd.DataFrame(registros)


def gerar_recontagem_inteligente(
    caminho_json: Path,
    diretorio_saida: Path = DIRETORIO_SAIDA_PADRAO
) -> Path:
    """
    Gera arquivo Excel de recontagem inteligente a partir de um JSON de contagem.

    Entrada:
        data/processado/contagens_local/contagem_{LOCAL}.json

    Saída:
        output/recontagem_{LOCAL}.xlsx
    """
    dados_json = carregar_json_contagem(caminho_json)

    localizacao = dados_json.get("localizacao", "")
    nome_local = normalizar_localizacao_para_arquivo(localizacao)

    diretorio_saida.mkdir(parents=True, exist_ok=True)
    caminho_saida = diretorio_saida / f"recontagem_{nome_local}.xlsx"

    df_itens = itens_json_para_dataframe(dados_json)
    df_recontagem = preparar_dataframe_recontagem(df_itens)
    df_nao_esperados = preparar_dataframe_nao_esperados(dados_json)
    df_resumo = montar_resumo_recontagem(
        dados_json=dados_json,
        df_itens=df_itens,
        df_recontagem=df_recontagem,
        df_nao_esperados=df_nao_esperados
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        # Aba principal de recontagem
        df_recontagem.to_excel(
            writer,
            sheet_name="Recontagem",
            index=False,
            startrow=1
        )

        # Aba de resumo
        df_resumo.to_excel(
            writer,
            sheet_name="Resumo",
            index=False
        )

        # Aba de produtos/códigos não esperados
        df_nao_esperados.to_excel(
            writer,
            sheet_name="Nao_Esperados",
            index=False
        )

        # Aba técnica com todos os itens da contagem
        df_itens.to_excel(
            writer,
            sheet_name="Base_Contagem",
            index=False
        )

        ws_recontagem = writer.sheets["Recontagem"]
        ws_resumo = writer.sheets["Resumo"]
        ws_nao_esperados = writer.sheets["Nao_Esperados"]
        ws_base = writer.sheets["Base_Contagem"]

        total_linhas_recontagem = len(df_recontagem) + 2
        total_colunas_recontagem = len(df_recontagem.columns)

        estilizar_aba_recontagem(
            ws_recontagem,
            total_linhas=total_linhas_recontagem,
            total_colunas=total_colunas_recontagem
        )

        estilizar_aba_simples(
            ws_resumo,
            total_linhas=len(df_resumo) + 1,
            total_colunas=len(df_resumo.columns)
        )

        estilizar_aba_simples(
            ws_nao_esperados,
            total_linhas=len(df_nao_esperados) + 1,
            total_colunas=len(df_nao_esperados.columns)
        )

        estilizar_aba_simples(
            ws_base,
            total_linhas=len(df_itens) + 1,
            total_colunas=len(df_itens.columns)
        )

        # Aba técnica fica oculta para não poluir o uso operacional
        ws_base.sheet_state = "hidden"

    logger.info(f"Recontagem inteligente gerada em: {caminho_saida}")
    logger.info(f"Localização: {localizacao}")
    logger.info(f"Itens divergentes para recontagem: {len(df_recontagem)}")
    logger.info(f"Produtos não esperados: {len(df_nao_esperados)}")

    return caminho_saida


def gerar_recontagem_por_localizacao(
    localizacao: str,
    diretorio_contagens: Path = DIRETORIO_CONTAGENS_PADRAO,
    diretorio_saida: Path = DIRETORIO_SAIDA_PADRAO
) -> Path:
    """
    Gera recontagem inteligente buscando automaticamente o JSON
    de uma localização.

    Exemplo:
        localizacao = "A1"

    Procura:
        data/processado/contagens_local/contagem_A1.json

    Gera:
        output/recontagem_A1.xlsx
    """
    nome_local = normalizar_localizacao_para_arquivo(localizacao)
    caminho_json = diretorio_contagens / f"contagem_{nome_local}.json"

    return gerar_recontagem_inteligente(
        caminho_json=caminho_json,
        diretorio_saida=diretorio_saida
    )


def listar_jsons_contagem(
    diretorio_contagens: Path = DIRETORIO_CONTAGENS_PADRAO
) -> List[Path]:
    """
    Lista arquivos JSON de contagem disponíveis.
    """
    diretorio_contagens = Path(diretorio_contagens)

    if not diretorio_contagens.exists():
        return []

    return sorted(diretorio_contagens.glob("contagem_*.json"))


if __name__ == "__main__":
    """
    Teste manual.

    Para testar:
    1. Gere ou tenha uma sessão JSON em:
       data/processado/contagens_local/

    2. Rode:
       python scripts/recontagem_inteligente.py
    """

    try:
        jsons = listar_jsons_contagem()

        if not jsons:
            print("⚠️ Nenhum JSON de contagem encontrado em data/processado/contagens_local/")
        else:
            caminho_json_teste = jsons[0]

            print(f"Usando JSON de teste: {caminho_json_teste}")

            caminho_excel = gerar_recontagem_inteligente(
                caminho_json=caminho_json_teste
            )

            print(f"✅ Recontagem gerada com sucesso: {caminho_excel}")

    except Exception as erro:
        print(f"❌ Erro ao gerar recontagem inteligente: {erro}")