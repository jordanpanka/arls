import os
from dotenv import load_dotenv

# Does not override variables already set in the environment,
# so docker-compose env always wins over a local .env file.
load_dotenv()

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "docs")

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", OLLAMA_URL)
OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY")

GEN_MODEL = os.getenv("GEN_MODEL", "llama3:latest")
EMBED_MODEL = os.getenv("EMBED_MODEL", "embeddinggemma:latest")
GEN_MODEL_CLOUD = os.getenv("GEN_MODEL_CLOUD")
EMBED_MODEL_CLOUD = os.getenv("EMBED_MODEL_CLOUD") or os.getenv("OLLAMA_EMBED_MODEL")
EMBED_BASE_URL = os.getenv("EMBED_BASE_URL", f"{OLLAMA_URL}/api")

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "http://rtxsrv.aut.bme.hu:4000/v1")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "aut-llm")

# Dimension of EMBED_MODEL output. embeddinggemma -> 768.
EMBED_DIM = int(os.getenv("EMBED_DIM", "768"))

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")
CODE_GRAPH_LIMIT = int(os.getenv("CODE_GRAPH_LIMIT", "500000"))

# Persisted code metrics live in MSSQL behind the .NET backend; the RAG workflow
# reads them through its internal endpoint. The key must match Internal:ApiKey there.
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:5293")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "local-dev-internal-key-change-me")

CHAT_DEFAULT_MODE = os.getenv("CHAT_DEFAULT_MODE", "adaptive_rag")
ROUTER_ESCALATION = os.getenv("ROUTER_ESCALATION", "true").lower() in ("1", "true", "yes")
LLM_LOCAL_FALLBACK = os.getenv("LLM_LOCAL_FALLBACK", "true").lower() in ("1", "true", "yes")
HIERARCHY_SUMMARIES = os.getenv("HIERARCHY_SUMMARIES", "true").lower() in ("1", "true", "yes")
SPARSE_VECTORS = os.getenv("SPARSE_VECTORS", "false").lower() in ("1", "true", "yes")
SPARSE_VECTOR_NAME = os.getenv("SPARSE_VECTOR_NAME", "bm25")
AGENT_TRACE_ENABLED = os.getenv("AGENT_TRACE_ENABLED", "true").lower() in ("1", "true", "yes")
AGENT_TRACE_DIR = os.getenv(
    "AGENT_TRACE_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval", "traces"),
)
