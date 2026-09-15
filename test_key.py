import os
from dotenv import load_dotenv
import dashscope
from dashscope import TextEmbedding

load_dotenv()
api_key = os.getenv("DASHSCOPE_API_KEY", "").strip().strip('"').strip("'")

print(f"1. Loaded Key Prefix: {api_key[:6]}... (Length: {len(api_key)})")

if not api_key.startswith("sk-"):
    print("❌ ERROR: Key does not start with 'sk-'. Check your .env file.")
    exit(1)

# Test 1: Standard Domestic Endpoint (Default: dashscope.aliyuncs.com)
print("\nTesting Domestic Endpoint (Beijing/Hangzhou)...")
dashscope.api_key = api_key
dashscope.base_http_api_url = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
resp = TextEmbedding.call(model="text-embedding-v3", input="test", dimension=1024)

if resp.status_code == 200:
    print(" Domestic Endpoint connected successfully!")
    exit(0)
else:
    print(f"Domestic failed: {resp.code} - {resp.message}")

# Test 2: International Endpoint (Singapore/HK: dashscope-intl.aliyuncs.com)
print("\nTesting International Endpoint (Singapore/International)...")
dashscope.base_http_api_url = "https://dashscope-intl.aliyuncs.com/api/v1"
resp_intl = TextEmbedding.call(model="text-embedding-v3", input="test", dimension=1024)

if resp_intl.status_code == 200:
    print(" International Endpoint connected successfully!")
    print("\n👉 ACTION REQUIRED: Your account is on Alibaba Cloud International.")
else:
    print(f"International failed: {resp_intl.code} - {resp_intl.message}")