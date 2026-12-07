"""Test OpenRouter and NVIDIA Build endpoint connectivity and verify model configurations.

Usage:
    python scripts/test_providers.py
"""

import os
from pathlib import Path

import httpx
import yaml


def load_env_file(filepath: Path) -> dict[str, str]:
    env_vars = {}
    if not filepath.exists():
        return env_vars
    with open(filepath, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env_vars[k.strip()] = v.strip()
    return env_vars


def test_openrouter(api_key: str, model_id: str) -> bool:
    print(f"\n--- Testing OpenRouter with model: {model_id} ---")
    if not api_key:
        print("[-] Skipping: OPENROUTER_API_KEY is not set.")
        return False

    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "HTTP-Referer": "https://github.com/fastapi/fastapi",
        "X-Title": "RepoSage Evaluation",
    }
    payload = {
        "model": model_id,
        "messages": [{"role": "user", "content": "Respond with 'OK' and nothing else."}],
        "max_tokens": 10,
        "temperature": 0.0,
    }

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                result = resp.json()["choices"][0]["message"]["content"].strip()
                print(f"[+] OpenRouter success: response='{result}'")
                return True
            else:
                print(f"[-] OpenRouter HTTP {resp.status_code}: {resp.text}")
                return False
    except Exception as e:
        print(f"[-] OpenRouter connection failed: {e}")
        return False


def test_nvidia(api_key: str, model_id: str) -> bool:
    print(f"\n--- Testing NVIDIA Build with model: {model_id} ---")
    if not api_key:
        print("[-] Skipping: NVIDIA_BUILD_API_KEY is not set.")
        return False

    url = "https://integrate.api.nvidia.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
    }
    payload = {
        "model": model_id,
        "messages": [{"role": "user", "content": "Respond with 'OK' and nothing else."}],
        "max_tokens": 10,
        "temperature": 0.0,
    }

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                result = resp.json()["choices"][0]["message"]["content"].strip()
                print(f"[+] NVIDIA Build success: response='{result}'")
                return True
            else:
                print(f"[-] NVIDIA Build HTTP {resp.status_code}: {resp.text}")
                return False
    except Exception as e:
        print(f"[-] NVIDIA Build connection failed: {e}")
        return False


def main() -> None:
    root_dir = Path(__file__).resolve().parent.parent
    env_vars = load_env_file(root_dir / ".env")
    openrouter_key = os.getenv("OPENROUTER_API_KEY") or env_vars.get("OPENROUTER_API_KEY", "")
    nvidia_key = os.getenv("NVIDIA_BUILD_API_KEY") or env_vars.get("NVIDIA_BUILD_API_KEY", "")

    config_path = root_dir / "configs" / "models.yaml"
    with open(config_path, encoding="utf-8") as f:
        models_cfg = yaml.safe_load(f)

    gen_model = models_cfg["roles"]["generator"]["primary"]["model_id"]
    judge_model = models_cfg["roles"]["judge"]["primary"]["model_id"]
    nv_model = models_cfg["roles"]["generator"]["tertiary"]["model_id"]

    print("Configured Model Roles:")
    print(f"  Generator (OpenRouter): {gen_model}")
    print(f"  Judge (OpenRouter):     {judge_model}")
    print(f"  Fallback (NVIDIA):      {nv_model}")

    test_openrouter(openrouter_key, gen_model)
    test_nvidia(nvidia_key, nv_model)


if __name__ == "__main__":
    main()
