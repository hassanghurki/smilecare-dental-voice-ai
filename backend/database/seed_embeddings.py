"""
database/seed_embeddings.py — Seeding utility to generate OpenAI embeddings for FAQs.

Fetches all rows from faq_knowledge_base, generates a 1536-dimensional vector
using the text-embedding-3-small model, and updates the records in Supabase.
"""

import asyncio
from openai import OpenAI
from config import settings
from database.client import get_client
from utils.logger import get_logger

logger = get_logger(__name__)

async def seed_faq_embeddings():
    db = get_client()
    
    # Initialize OpenAI client
    openai_client = OpenAI(api_key=settings.openai_api_key)
    
    # 1. Fetch all FAQ records
    try:
        res = db.table("faq_knowledge_base").select("id, question, embedding").execute()
        faqs = res.data or []
        logger.info(f"Found {len(faqs)} FAQ records in database.")
    except Exception as e:
        logger.error(f"Failed to fetch FAQs from database: {e}")
        return

    updated_count = 0

    # 2. Iterate and generate embeddings
    for row in faqs:
        faq_id = row["id"]
        question = row["question"]
        existing_embedding = row.get("embedding")
        
        if existing_embedding is not None:
            logger.info(f"Skipping FAQ {faq_id} - Embedding already populated.")
            continue
            
        logger.info(f"Generating embedding for: '{question}'")
        
        try:
            # Call OpenAI Embedding API
            response = openai_client.embeddings.create(
                input=question,
                model="text-embedding-3-small"
            )
            embedding = response.data[0].embedding
            
            # Verify length is 1536
            if len(embedding) != 1536:
                logger.error(f"Generated embedding dimension is {len(embedding)}, expected 1536.")
                continue
                
            # Update Supabase
            db.table("faq_knowledge_base").update({
                "embedding": embedding
            }).eq("id", faq_id).execute()
            
            updated_count += 1
            logger.info(f"Successfully updated embedding for FAQ {faq_id}.")
            
            # Simple rate limiting break
            await asyncio.sleep(0.5)
            
        except Exception as e:
            logger.error(f"Failed to generate/update embedding for FAQ {faq_id}: {e}")

    logger.info(f"Seeding completed. Updated {updated_count} records.")

if __name__ == "__main__":
    asyncio.run(seed_faq_embeddings())
