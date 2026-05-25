import json
import time
from pathlib import Path

import pandas as pd
import requests

CONFIG_PATH = Path("config/bling_credentials.json")
BASE_URL = "https://api.bling.com.br/Api/v3"
PARCIAL_CSV = Path("data/processado/base_api_parcial.csv")


def carregar_token() -> str:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)
    return config.get("access_token", "")


def testar_com_codigos(codigos: list, lote: int = 1):
    token = carregar_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json"
    }
    
    url = f"{BASE_URL}/estoques/saldos"
    
    # Monta params com codigos[]
    params = {"filtroSaldoEstoque": 1}
    for i, cod in enumerate(codigos):
        params[f"codigos[{i}]"] = cod
    
    print(f"\n{'='*60}")
    print(f"TESTE LOTE {lote}: {len(codigos)} códigos")
    print(f"Primeiros 3: {codigos[:3]}")
    print(f"{'='*60}")
    
    inicio = time.time()
    response = requests.get(url, headers=headers, params=params, timeout=60)
    fim = time.time()
    
    print(f"Status: {response.status_code}")
    print(f"Tempo: {round(fim - inicio, 2)}s")
    print(f"URL length: {len(response.url)} chars")
    
    if response.status_code == 200:
        dados = response.json()
        
        if "data" in dados and dados["data"]:
            primeiro = dados["data"][0]
            print(f"\nRegistros retornados: {len(dados['data'])}")
            print(f"Chaves do registro: {list(primeiro.keys())}")
            print(f"\nPrimeiro registro:")
            print(json.dumps(primeiro, ensure_ascii=False, indent=2))
            
            # Verifica localizacao
            tem_loc = any("localizacao" in str(v) for v in primeiro.values())
            print(f"\n{'✅ LOCALIZACAO ENCONTRADA!' if tem_loc else '❌ Sem localizacao visivel'}")
            
            # Verifica saldo
            saldo_keys = [k for k in primeiro.keys() if "saldo" in k.lower()]
            print(f"Chaves de saldo: {saldo_keys}")
            
        else:
            print("data vazio ou ausente")
            print(json.dumps(dados, ensure_ascii=False, indent=2)[:1000])
    else:
        print(f"Erro {response.status_code}:")
        print(response.text[:500])


def main():
    print("TESTANDO /estoques/saldos COM CÓDIGOS INFORMADOS")
    
    # Tenta carregar códigos da base já gerada
    if PARCIAL_CSV.exists():
        df = pd.read_csv(PARCIAL_CSV)
        codigos = df["cod"].astype(str).tolist()
        print(f"Códigos carregados da base gerada: {len(codigos)}")
    else:
        # Fallback: códigos que você viu antes
        codigos = ["84116", "84115", "84114", "84117", "1003", "1010"]
        print("Base não encontrada, usando códigos de teste")
    
    # TESTE 1: Poucos códigos (6)
    testar_com_codigos(codigos[:6], lote=1)
    
    # TESTE 2: Médio lote (50) - se o anterior funcionar
    if len(codigos) >= 50:
        time.sleep(1)
        testar_com_codigos(codigos[:50], lote=2)
    
    # TESTE 3: Grande lote (100) - se o anterior funcionar
    if len(codigos) >= 100:
        time.sleep(1)
        testar_com_codigos(codigos[:100], lote=3)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Erro: {e}")