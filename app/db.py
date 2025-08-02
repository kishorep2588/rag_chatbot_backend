import os
from passlib.context import CryptContext
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

# Load environment variables from .env file
load_dotenv()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# MongoDB connection
MONGODB_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
client = AsyncIOMotorClient(MONGODB_URL)
db = client["rag_app"]

user_collection = db['users']
pdf_chunks_collection = db['pdf_collection']

def get_password_hash(password):
    return pwd_context.hash(password)

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

async def get_user(username):
    if user_collection is None:
        raise Exception("Database not initialized")
    user_doc = await user_collection.find_one({"username": username})
    return user_doc

async def create_user(username, password, role, email):
    if user_collection is None:
        raise Exception("Database not initialized")
    hashed_password = get_password_hash(password)
    user_doc = {"username": username, "hashed_password": hashed_password, "role": role, "email": email}
    result = await user_collection.insert_one(user_doc)
    user_doc["_id"] = result.inserted_id
    return user_doc

async def pdf_file_exists(filename: str):
    if pdf_chunks_collection is None:
        raise Exception("Database not initialized")
    doc = await pdf_chunks_collection.find_one({"filename": filename})
    return doc is not None

async def insert_pdf_chunks(filename: str, chunks: list):
    if pdf_chunks_collection is None:
        raise Exception("Database not initialized")
    doc = {"filename": filename, "chunks": chunks}
    await pdf_chunks_collection.insert_one(doc)

async def get_pdf_chunks(filename: str):
    if pdf_chunks_collection is None:
        raise Exception("Database not initialized")
    doc = await pdf_chunks_collection.find_one({"filename": filename})
    if doc:
        return doc["chunks"]
    return []





