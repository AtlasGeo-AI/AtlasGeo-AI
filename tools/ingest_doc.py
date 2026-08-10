from markitdown import MarkItDown
from pathlib import Path

def convert_to_clean_markdown(file_path: str, output_dir: str = "vault_obsidian/Docs_Normativas") -> str:
    input_path = Path(file_path)
    output_path = Path(output_dir) / f"{input_path.stem}.md"
    
    # Conversión local sin consumir tokens de LLM
    md = MarkItDown()
    result = md.convert(str(input_path))
    
    # Guardar en el Vault de Obsidian
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(result.text_content, encoding="utf-8")
    
    return str(output_path)