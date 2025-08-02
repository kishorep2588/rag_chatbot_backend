from pydantic import BaseModel, Field
from typing import Optional, List

class User(BaseModel):
    username: str 
    email: str 
    hashed_password: str
    role: str

class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    role: str

class UserResponse(BaseModel):
    id: str
    username: str
    role: str

class UserLogin(BaseModel):
    username: str
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str