"""Index backend/data/knowledge documents for chatbot retrieval."""

from app.core.db import get_sessionmaker
from app.services.chatbot.rag.indexer import KNOWLEDGE_DIR, index_knowledge


def main() -> None:
    with get_sessionmaker()() as db:
        count = index_knowledge(db)
    print(f"Indexed {count} knowledge chunks from {KNOWLEDGE_DIR}")


if __name__ == "__main__":
    main()
