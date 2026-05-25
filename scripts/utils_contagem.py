import re
import unicodedata
from typing import Any


def remover_acentos(texto: str) -> str:
    """
    Remove acentos de uma string.
    """
    if texto is None:
        return ""

    texto = str(texto)

    return "".join(
        c for c in unicodedata.normalize("NFKD", texto)
        if not unicodedata.combining(c)
    )


def normalizar_codigo_bip(codigo: Any) -> str:
    """
    Normaliza o código lido pelo scanner.

    Regras:
    - converte para string
    - remove espaços externos
    - remove quebras de linha/tab
    - remove sufixo .0 quando vem de Excel/CSV
    - compara de forma case-insensitive usando upper()
    """
    if codigo is None:
        return ""

    codigo = str(codigo).strip()
    codigo = codigo.replace("\n", "").replace("\r", "").replace("\t", "")
    codigo = codigo.replace(" ", "")

    if codigo.endswith(".0"):
        codigo = codigo[:-2]

    return codigo.upper()


def normalizar_localizacao_para_arquivo(localizacao: Any) -> str:
    """
    Transforma uma localização em nome seguro de arquivo.
    """
    if localizacao is None:
        localizacao = ""

    texto = str(localizacao).strip()

    if not texto:
        texto = "SEM_LOCALIZACAO"

    texto = remover_acentos(texto).upper()
    texto = re.sub(r"[^A-Z0-9]+", "_", texto)
    texto = texto.strip("_")

    return texto or "SEM_LOCALIZACAO"


def to_int_safe(valor: Any) -> int:
    """
    Converte valores numéricos para inteiro de forma segura.
    """
    if valor is None:
        return 0

    try:
        if isinstance(valor, str):
            valor = valor.strip().replace(",", ".")
            if valor == "":
                return 0

        return int(float(valor))
    except Exception:
        return 0


def calcular_diferenca(contado: Any, sistema: Any) -> int:
    """
    Calcula diferença entre contagem física e estoque do sistema.

    diferença = contado - sistema
    """
    contado_int = to_int_safe(contado)
    sistema_int = to_int_safe(sistema)

    return contado_int - sistema_int


def classificar_status(contado: Any, sistema: Any) -> str:
    """
    Classifica status simples da contagem.
    """
    diferenca = calcular_diferenca(contado, sistema)

    return "OK" if diferenca == 0 else "DIVERGENTE"


def classificar_criticidade(contado: Any, sistema: Any) -> str:
    """
    Classifica criticidade da divergência.

    Regras:
    - OK: diferença = 0
    - CRITICO: sistema = 0 e contado > 0
    - ALTO: diferença absoluta > 5
    - MEDIO: diferença absoluta <= 5
    """
    contado_int = to_int_safe(contado)
    sistema_int = to_int_safe(sistema)
    diferenca = contado_int - sistema_int

    if diferenca == 0:
        return "OK"

    if sistema_int == 0 and contado_int > 0:
        return "CRITICO"

    if abs(diferenca) > 5:
        return "ALTO"

    return "MEDIO"