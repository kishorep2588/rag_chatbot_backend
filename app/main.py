import os
from fastapi import FastAPI, Depends, HTTPException, status, UploadFile, File, Body
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm, HTTPBearer, HTTPAuthorizationCredentials
from typing import Optional, List
from jose import JWTError, jwt
from app.schemas import User, UserCreate, UserResponse, UserLogin, Token
from app import auth
from app.db import get_user, create_user, get_password_hash, verify_password, pdf_file_exists, insert_pdf_chunks, get_pdf_chunks
from PyPDF2 import PdfReader
from langchain.text_splitter import CharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_google_genai import GoogleGenerativeAIEmbeddings, ChatGoogleGenerativeAI
from langchain.memory import ConversationBufferMemory

from dotenv import load_dotenv

load_dotenv()

app = FastAPI()
# Use HTTPBearer for simple Bearer token authentication in Swagger
bearer_scheme = HTTPBearer()
# Keep OAuth2PasswordBearer for the /token endpoint
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

async def authenticate_user(username: str, password: str):
    user = await get_user(username)
    print(user)
    if not user:
        return False
    # if not verify_password(password, user.hashed_password):
    #     return False
    return user

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        token = credentials.credentials
        payload = jwt.decode(token, auth.JWT_SECRET, algorithms=[auth.JWT_ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    user = await get_user(username)
    if user is None:
        raise credentials_exception
    return user

async def get_current_active_user(current_user=Depends(get_current_user)):
    return current_user

async def get_current_admin_user(current_user=Depends(get_current_user)):
    if current_user['role'] != "admin":
        raise HTTPException(status_code=403, detail="Not enough permissions")
    return current_user

@app.post("/register", response_model=UserResponse)
async def register_user(
    user: UserCreate
):
    existing_user = await get_user(user.username)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already exists"
        )
    
    user_doc = await create_user(user.username, user.password, user.role, user.email)
    return UserResponse(id=str(user_doc["_id"]), username=user_doc["username"], role=user_doc["role"])

@app.post("/login", response_model=Token)
async def login_user(user_data: UserLogin):
    user = await authenticate_user(user_data.username, user_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = auth.create_access_token(data={"sub": user['username']})
    return Token(access_token=access_token, token_type="bearer")

@app.post("/token", response_model=Token)
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    """
    OAuth2 compatible token login, for Swagger UI authentication
    """
    user = await authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = auth.create_access_token(data={"sub": user['username']})
    return Token(access_token=access_token, token_type="bearer")

@app.get("/me", response_model=UserResponse)
async def read_users_me(current_user=Depends(get_current_active_user)):
    return UserResponse(id=str(current_user['_id']), username=current_user['username'], role=current_user['role'])

@app.get("/admin")
async def admin_only(current_user=Depends(get_current_admin_user)):
    return {"msg": f"Hello Admin {current_user['username']}"}

@app.post("/upload_file")
async def upload_file(
    files: List[UploadFile] = File(...),
    current_user=Depends(get_current_admin_user)
):
    texts = ""
    results = []
    for file in files:
        if file.content_type == "application/pdf":
            reader = PdfReader(file.file)
            for page in reader.pages:
                texts += page.extract_text() + "\n"
            splitter = CharacterTextSplitter(chunk_size=500, chunk_overlap=200)
            chunks = splitter.split_text(texts)
            print(len(chunks))
            # Check if filename already exists in MongoDB
            exists = await pdf_file_exists(file.filename)
            if exists:
                results.append({"filename": file.filename, "message": "File already exists"})
            else:
                await insert_pdf_chunks(file.filename, chunks)
                results.append({"filename": file.filename, "message": "File extracted successfully"})
        else:
            raise HTTPException(status_code=400, detail="Unsupported file type")

    return {"results": results}

@app.post("/generate_embeddings")
async def generate_embeddings(
    filenames: List[str] = Body(...),
    current_user=Depends(get_current_admin_user)
):
    # Fetch all chunks for the given filenames
    all_chunks = []
    for filename in filenames:
        doc = await get_pdf_chunks(filename)
        if not doc:
            continue
        for chunk in doc:
            all_chunks.append({"text": chunk, "metadata": {"filename": filename}})

    if not all_chunks:
        return {"message": "No chunks found for provided filenames."}

    ## invoking Gemini Embeddings Model along with Faiss database for storing embeddings
    # Generate embeddings using LangChain Google GenAI
    google_api_key = 'AIzaSyATswwJzy_RZQFexXgqWu_aztopfDWDbx8'
    # if not google_api_key:
    #     return {"error": "GOOGLE_API_KEY not set in environment."}

    texts = [chunk["text"] for chunk in all_chunks]
    metadatas = [chunk["metadata"] for chunk in all_chunks]

    faiss_db = FAISS.from_texts(
        texts=texts,
        embedding = GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001",
                                        google_api_key=google_api_key),
        metadatas=metadatas
    )
    faiss_db.save_local("faiss_index")
    return {"message": "Embeddings generated and stored in FAISS database."}

@app.post('/query')
async def query_embeddings(
    query: str = Body(...),
    current_user=Depends(get_current_active_user)
):
    google_api_key = 'AIzaSyATswwJzy_RZQFexXgqWu_aztopfDWDbx8'
    # if not google_api_key:
    #     return {"error": "GOOGLE_API_KEY not set in environment."}
    
    ## Retrieve the FAISS database
    faiss_db = FAISS.load_local("faiss_index",
                                 embeddings=GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001",
                                        google_api_key=google_api_key),
                                        allow_dangerous_deserialization=True)

    # Create retriever
    retriever = faiss_db.as_retriever(search_kwargs={"k":3})
    

    # Get top 3 relevant answers
    results = retriever.get_relevant_documents(query)
    answers = []
    for doc in results:
        answers.append({"text": doc.page_content, "metadata": doc.metadata})

    # Prepare conversation history for LLM
    memory = ConversationBufferMemory(return_messages=True)

    # Add user query
    memory.save_context({"input": query}, {"output": ""})
    # Add retrieved answers
    for idx, ans in enumerate(answers):
        memory.save_context({"input": f"Relevant answer {idx+1}: {ans['text']} (Source: {ans['metadata']['filename']})"}, {"output": ""})
    
    llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", google_api_key=google_api_key,
                             temperature=0.1,convert_system_message_to_human=True)
    
    conversation = memory.load_memory_variables({})["history"]

    # Compose prompt
    prompt = f"User query: {query}\nRelevant answers:\n" + "\n".join([f"{idx+1}. {ans['text']} (Source: {ans['metadata']['filename']})" for idx, ans in enumerate(answers)])

    response = llm.invoke([prompt], memory=memory)

    #print(response)

    formatted_answers = [
        {
            "rank": idx + 1,
            "answer": ans["text"],
            "source": ans["metadata"]["filename"]
        }
        for idx, ans in enumerate(answers)
    ]

    formatted_response = {
        "query": query,
        "top_3_answers": formatted_answers,
        "llm_summary": response
    }

    return formatted_response
