import os
from pathlib import Path

import chromadb

from google import genai
from google.genai import types

from langchain_text_splitters import RecursiveCharacterTextSplitter

from django.conf import settings


# ==========================================
# CONFIGURATION
# ==========================================

CHROMA_DB_PATH = Path(settings.BASE_DIR) / "chroma_db"

COLLECTION_NAME = "vora_resume_chunks_gemini"

EMBEDDING_MODEL_NAME = "gemini-embedding-001"

EMBEDDING_DIMENSIONS = 768

CHUNK_SIZE = 700
CHUNK_OVERLAP = 100
DEFAULT_TOP_K = 4


# ==========================================
# GEMINI CLIENT
# ==========================================

def get_gemini_client():

    api_key = os.getenv("VORA_GEMINI_API_KEY")

    if not api_key:
        raise ValueError("VORA_GEMINI_API_KEY is not configured.")

    return genai.Client(api_key=api_key)


# ==========================================
# CHROMADB CLIENT
# ==========================================

chroma_client = chromadb.PersistentClient(
    path=str(CHROMA_DB_PATH)
)

resume_collection = chroma_client.get_or_create_collection(
    name=COLLECTION_NAME,
    metadata={"hnsw:space": "cosine"},
)


# ==========================================
# TEXT SPLITTER
# ==========================================

def split_resume_text(resume_text):

    if not isinstance(resume_text, str) or not resume_text.strip():
        return []

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    return [
        chunk.strip()
        for chunk in splitter.split_text(resume_text)
        if chunk.strip()
    ]


# ==========================================
# CREATE GEMINI EMBEDDINGS
# ==========================================

def create_embeddings(texts, task_type="RETRIEVAL_DOCUMENT"):

    if not texts:
        return []

    client = get_gemini_client()

    embeddings = []

    batch_size = 10

    for start in range(0, len(texts), batch_size):

        batch = texts[start:start + batch_size]

        response = client.models.embed_content(
            model=EMBEDDING_MODEL_NAME,
            contents=batch,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=EMBEDDING_DIMENSIONS,
            ),
        )

        if not response.embeddings:
            raise ValueError("Gemini returned no embeddings.")

        embeddings.extend(
            [item.values for item in response.embeddings]
        )

    return embeddings


# ==========================================
# INDEX RESUME
# ==========================================

def index_resume(resume_text, user_id, resume_id):

    if not isinstance(resume_text, str) or not resume_text.strip():
        return 0

    chunks = split_resume_text(resume_text)

    if not chunks:
        return 0

    user_id = int(user_id)
    resume_id = int(resume_id)

    embeddings = create_embeddings(
        chunks,
        task_type="RETRIEVAL_DOCUMENT",
    )

    chunk_ids = [
        f"user_{user_id}_resume_{resume_id}_chunk_{index}"
        for index in range(len(chunks))
    ]

    metadatas = [
        {
            "user_id": user_id,
            "resume_id": resume_id,
            "chunk_index": index,
        }
        for index in range(len(chunks))
    ]

    resume_collection.delete(
        where={
            "$and": [
                {"user_id": user_id},
                {"resume_id": resume_id},
            ]
        }
    )

    resume_collection.add(
        ids=chunk_ids,
        documents=chunks,
        embeddings=embeddings,
        metadatas=metadatas,
    )

    return len(chunks)


# ==========================================
# RETRIEVE RELEVANT CHUNKS
# ==========================================

def retrieve_relevant_chunks(
    question,
    user_id,
    resume_id,
    top_k=DEFAULT_TOP_K,
):

    if not isinstance(question, str) or not question.strip():
        return []

    if not user_id or not resume_id:
        return []

    user_id = int(user_id)
    resume_id = int(resume_id)

    existing_ids = resume_collection.get(
        where={
            "$and": [
                {"user_id": user_id},
                {"resume_id": resume_id},
            ]
        },
        include=[],
    )["ids"]

    if not existing_ids:
        return []

    query_embedding = create_embeddings(
        [question],
        task_type="RETRIEVAL_QUERY",
    )[0]

    results = resume_collection.query(
        query_embeddings=[query_embedding],
        n_results=min(top_k, len(existing_ids)),
        where={
            "$and": [
                {"user_id": user_id},
                {"resume_id": resume_id},
            ]
        },
        include=["documents", "metadatas", "distances"],
    )

    documents = results.get("documents") or []

    if not documents or not documents[0]:
        return []

    return documents[0]


# ==========================================
# BUILD RESUME CONTEXT
# ==========================================

def get_resume_context(question, resume_text, user_id, resume_id):

    if not isinstance(resume_text, str) or not resume_text.strip():
        return ""

    if not user_id or not resume_id:
        return ""

    existing_ids = resume_collection.get(
        where={
            "$and": [
                {"user_id": int(user_id)},
                {"resume_id": int(resume_id)},
            ]
        },
        include=[],
    )["ids"]

    if not existing_ids:

        index_resume(
            resume_text=resume_text,
            user_id=user_id,
            resume_id=resume_id,
        )

    chunks = retrieve_relevant_chunks(
        question=question,
        user_id=user_id,
        resume_id=resume_id,
    )

    return "\n\n".join(chunks)