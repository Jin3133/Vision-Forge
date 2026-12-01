import os
import sys
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# PyInstaller 打包后，使用 sys._MEIPASS 作为资源路径基础
if getattr(sys, 'frozen', False):
    _BASE_DIR = Path(sys._MEIPASS)
else:
    _BASE_DIR = Path(__file__).resolve().parent  # backend/ 目录


class Settings(BaseSettings):
    # === 基础配置 ===
    PROJECT_NAME: str = "Vision-Forge V2.0"
    DEBUG_MODE: bool = True

    # === 黑板状态持久化 ===
    STATE_PERSIST_ENABLED: bool = True
    STATE_DB_PATH: str = str(_BASE_DIR / "vision_forge_state.db")

    # === RAG 知识库配置 ===
    # RAG_BACKEND 可选: "chroma"(本地向量库, 默认) | "ragflow"(远程服务) | "none"(关闭检索)
    RAG_BACKEND: str = "chroma"
    CHROMA_PERSIST_DIR: str = str(_BASE_DIR / "assets" / "vector_database")
    CHROMA_COLLECTION: str = "vision_forge_papers"

    # === 数据库与安全 (加上默认值，彻底解决启动报错) ===
    DATABASE_URL: str = "sqlite:///./vision_forge.db"
    SECRET_KEY: str = "dev_key_only_for_testing_12345"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080
    DEFAULT_ADMIN_USERNAME: str = ""
    DEFAULT_ADMIN_PASSWORD: str = ""
    # 逗号分隔；开发环境默认只允许本地 Vite。生产环境应填写真实前端域名。
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    EXPERIMENT_ARTIFACT_ROOT: str = str(_BASE_DIR / "artifacts" / "experiments")
    TRAINING_MAX_CONCURRENT: int = 1
    MLFLOW_TRACKING_ENABLED: bool = True
    MLFLOW_TRACKING_URI: str = f"sqlite:///{_BASE_DIR / 'mlflow.db'}"
    MLFLOW_ARTIFACT_ROOT: str = str(_BASE_DIR / "artifacts" / "mlflow")
    MLFLOW_EXPERIMENT_NAME: str = "vision-forge-image-classification"
    MLFLOW_UI_URL: str = "http://127.0.0.1:5000"
    DATASET_STORAGE_ROOT: str = str(_BASE_DIR / "artifacts" / "datasets")
    DATASET_MAX_UPLOAD_MB: int = 100
    DATASET_MAX_EXTRACTED_MB: int = 500
    DATASET_MAX_FILES: int = 10_000
    DATASET_MAX_IMAGE_PIXELS: int = 40_000_000
    # === Label Studio 标注服务（凭据仅从环境变量注入） ===
    LABEL_STUDIO_ENABLED: bool = False
    LABEL_STUDIO_URL: str = "http://127.0.0.1:8080"
    LABEL_STUDIO_PUBLIC_URL: str = "http://127.0.0.1:8080"
    LABEL_STUDIO_API_KEY: str = ""
    LABEL_STUDIO_WEBHOOK_SECRET: str = ""
    LABEL_STUDIO_LOCAL_FILES_ROOT: str = "/label-studio/files"

    # === 大模型配置 (统一从 .env 读取，切勿把真实 Key 写进源码) ===
    OPENAI_API_KEY: str = ""
    OPENAI_API_BASE: str = "https://spark-api-open.xf-yun.com/v1"
    SPARK_MODEL_VERSION: str = "generalv3.5"
    LLM_MAX_RETRIES: int = 2  # LLM 调用失败时的重试次数

    # 其他默认占位 (防止 KeyError)
    SPARK_APP_ID: str = ""
    SPARK_API_SECRET: str = ""
    SPARK_API_KEY: str = ""
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_MODEL: str = "deepseek-v4-flash"
    KIMI_API_KEY: str = ""
    CHATGLM_API_KEY: str = ""
    RAGFLOW_API_KEY: str = ""
    RAGFLOW_BASE_URL: str = "http://127.0.0.1:9380/v1/api"
    RAGFLOW_KB_ID: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
print("✅ 配置加载成功！")
