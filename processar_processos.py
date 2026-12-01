import os
import json
from collections import defaultdict

# Caminho para a pasta que contém as pastas das Varas na tua estrutura
DIRETORIO_BASE = "outputs_json"

PASTAS_ALVO = [
    "04 FAZENDA PUBLICA DE CENTRAL",
    "08 FAZENDA PUBLICA DE CENTRAL",
    "13 FAZENDA PUBLICA DE CENTRAL",
    "SETOR DE EXECUCOES FAZENDA PUBLICA DE CENTRAL"
]

def processar_arquivos():
    base_dados = defaultdict(list)
    assuntos_contagem = defaultdict(int)
    
    # Percorre cada pasta alvo dentro de outputs_json
    for pasta_nome in PASTAS_ALVO:
        caminho_pasta = os.path.join(DIRETORIO_BASE, pasta_nome)
        if not os.path.exists(caminho_pasta):
            print(f"Aviso: Pasta não encontrada -> {caminho_pasta}")
            continue
            
        for raiz, _, arquivos in os.walk(caminho_pasta):
            for arquivo in arquivos:
                if arquivo.endswith(".json"):
                    caminho_completo = os.path.join(raiz, arquivo)
                    try:
                        with open(caminho_completo, "r", encoding="utf-8") as f:
                            dados_proc = json.load(f)
                            
                            assunto = dados_proc.get("dados", {}).get("assunto", "Não especificado")
                            assuntos_contagem[assunto] += 1
                            
                            base_dados[assunto].append({
                                "num_processo": dados_proc.get("dados", {}).get("num_processo"),
                                "movimentacoes": dados_proc.get("movimentacoes", {})
                            })
                    except Exception as e:
                        print(f"Erro ao ler {caminho_completo}: {e}")

    print("\n--- PRINCIPAIS ASSUNTOS ENCONTRADOS ---")
    for assunto, qtd in sorted(assuntos_contagem.items(), key=lambda x: x[1], reverse=True):
        print(f"{assunto}: {qtd} processos")

    # Salva o consolidado na raiz do projeto (ou podes guardar na pasta 'tabelas' se preferires)
    with open("processos_consolidados.json", "w", encoding="utf-8") as f:
        json.dump(base_dados, f, ensure_ascii=False, indent=2)
    print("\nFicheiro 'processos_consolidados.json' gerado com sucesso na raiz do projeto!")

if __name__ == "__main__":
    processar_arquivos()