"""
환경 변수 및 전역 설정
"""
import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    """애플리케이션 설정"""
    
    # 데이터베이스
    DATABASE_URL: str = os.getenv("DATABASE_URL") or os.getenv("DB_URL")
    
    # JWT
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY")
    JWT_ALGORITHM: str = os.getenv("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    
    # Google OAuth (유튜브 영상 자동 게시용)
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET")
    
    # AWS S3
    AWS_ACCESS_KEY_ID: str = os.getenv("AWS_ACCESS_KEY_ID")
    AWS_SECRET_ACCESS_KEY: str = os.getenv("AWS_SECRET_ACCESS_KEY")
    AWS_REGION: str = os.getenv("AWS_REGION", "ap-northeast-2")
    S3_BUCKET_NAME: str = os.getenv("S3_BUCKET_NAME")
    
    # OpenAI
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY")
    
    # Pinecone
    PINECONE_API_KEY: str = os.getenv("PINECONE_API_KEY")

    # LangSmith
    LANGSMITH_TRACING: bool = os.getenv("LANGSMITH_TRACING", "false").lower() == "true"
    LANGSMITH_ENDPOINT: str = os.getenv("LANGSMITH_ENDPOINT")
    LANGSMITH_API_KEY: str = os.getenv("LANGSMITH_API_KEY")
    LANGSMITH_PROJECT: str = os.getenv("LANGSMITH_PROJECT")

    # HuggingFace
    HUGGINGFACEHUB_API_TOKEN: str = os.getenv("HUGGINGFACEHUB_API_TOKEN")

    # Tavily
    TAVILY_API_KEY: str = os.getenv("TAVILY_API_KEY")

    # 애플리케이션
    APP_NAME: str = "Meme Influencer API"
    APP_VERSION: str = "4.0.0"
    DEBUG: bool = os.getenv("DEBUG", "False").lower() == "true"
    MOCK_MODE: bool = os.getenv("MOCK_MODE", "False").lower() == "true"
    AI_PIPELINE_MOCK_MODE: bool = os.getenv("AI_PIPELINE_MOCK_MODE", "False").lower() == "true"
    AI_PIPELINE_DIRECT_MODE: bool = os.getenv("AI_PIPELINE_DIRECT_MODE", "False").lower() == "true"  # AI 함수 직접 호출
    
    # AI 파이프라인
    AI_PIPELINE_URL: str = os.getenv("AI_PIPELINE_URL", "http://localhost:8001")

    # 파인튜닝 모델 (RunPod Serverless)
    USE_FINETUNED_SCENARIO: bool = os.getenv("USE_FINETUNED_SCENARIO", "false").lower() == "true"
    RUNPOD_ENDPOINT_ID: str = os.getenv("RUNPOD_ENDPOINT_ID", "")
    RUNPOD_API_KEY: str = os.getenv("RUNPOD_API_KEY", "")
    GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY")  # Vertex AI용
    
    # CORS
    CORS_ORIGINS: list = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")


settings = Settings()
