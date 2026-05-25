import base64
import json
import secrets
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import requests


CONFIG_PATH = Path("config/bling_credentials.json")
AUTHORIZE_URL = "https://www.bling.com.br/Api/v3/oauth/authorize"
TOKEN_URL = "https://api.bling.com.br/Api/v3/oauth/token"
REDIRECT_URI = "https://oauth.pstmn.io/v1/callback"


def salvar_config(config: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def carregar_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}

    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            conteudo = f.read().strip()
            if not conteudo:
                return {}
            return json.loads(conteudo)
    except Exception:
        return {}


def gerar_basic_auth(client_id: str, client_secret: str) -> str:
    credenciais = f"{client_id}:{client_secret}"
    credenciais_base64 = base64.b64encode(credenciais.encode("utf-8")).decode("utf-8")
    return f"Basic {credenciais_base64}"


def gerar_url_autorizacao(client_id: str, state: str) -> str:
    return (
        f"{AUTHORIZE_URL}"
        f"?response_type=code"
        f"&client_id={client_id}"
        f"&state={state}"
    )


def extrair_code_e_state(url_callback: str) -> tuple[str, str]:
    parsed = urlparse(url_callback)
    query = parse_qs(parsed.query)

    code = query.get("code", [None])[0]
    state = query.get("state", [None])[0]

    if not code:
        raise ValueError("Não foi possível localizar o parâmetro 'code' na URL informada.")

    if not state:
        raise ValueError("Não foi possível localizar o parâmetro 'state' na URL informada.")

    return code, state


def trocar_code_por_token(client_id: str, client_secret: str, code: str) -> dict:
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "1.0",
        "Authorization": gerar_basic_auth(client_id, client_secret)
    }

    data = {
        "grant_type": "authorization_code",
        "code": code
    }

    response = requests.post(TOKEN_URL, headers=headers, data=data, timeout=60)

    if response.status_code >= 400:
        raise ValueError(
            f"Erro ao obter token | status={response.status_code} | resposta={response.text}"
        )

    return response.json()


def renovar_token(client_id: str, client_secret: str, refresh_token: str) -> dict:
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "1.0",
        "Authorization": gerar_basic_auth(client_id, client_secret)
    }

    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token
    }

    response = requests.post(TOKEN_URL, headers=headers, data=data, timeout=60)

    if response.status_code >= 400:
        raise ValueError(
            f"Erro ao renovar token | status={response.status_code} | resposta={response.text}"
        )

    return response.json()


def main():
    print("=== Configuração OAuth Bling ===\n")

    config_existente = carregar_config()

    client_id = input("Informe o Client ID: ").strip() or config_existente.get("client_id", "")
    client_secret = input("Informe o Client Secret: ").strip() or config_existente.get("client_secret", "")

    if not client_id or not client_secret:
        raise ValueError("Client ID e Client Secret são obrigatórios.")

    state_gerado = secrets.token_hex(16)
    url_autorizacao = gerar_url_autorizacao(client_id, state_gerado)

    print("\n1) Abra esta URL no navegador e autorize o aplicativo:\n")
    print(url_autorizacao)

    print("\n2) Depois da autorização, copie a URL final de callback e cole abaixo.")
    url_callback = input("\nCole aqui a URL final completa: ").strip()

    code, state_recebido = extrair_code_e_state(url_callback)

    if state_recebido != state_gerado:
        raise ValueError(
            "O parâmetro 'state' retornado é diferente do enviado. "
            "Interrompendo por segurança."
        )

    print("\n3) Trocando authorization code por tokens...")
    token_data = trocar_code_por_token(client_id, client_secret, code)

    config_final = {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": REDIRECT_URI,
        "access_token": token_data.get("access_token"),
        "refresh_token": token_data.get("refresh_token"),
        "token_type": token_data.get("token_type"),
        "expires_in": token_data.get("expires_in"),
        "scope": token_data.get("scope")
    }

    salvar_config(config_final)

    print("\n✅ Tokens gerados e salvos com sucesso em:")
    print(CONFIG_PATH.resolve())
    print("\nPróximo passo: usar esses dados no integrador da API do Bling.")


if __name__ == "__main__":
    main()