import os 
from dotenv import load_dotenv
load_dotenv()
import pandas as pd
from datetime import datetime
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
# --- SQL DB Connection Setup ---
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_USER = os.getenv("DB_USER")
DB_PASS = os.getenv("DB_PASS")
DB_NAME = os.getenv("DB_NAME")

# Create SQLAlchemy engine
engine = create_engine(f"mysql+pymysql://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}")

# --- Table Loader with Caching ---
def load_table(table_name):
    """Load a table from SQL DB and cache as a pandas DataFrame."""
    if not hasattr(load_table, "cache"):
        load_table.cache = {}
    if table_name not in load_table.cache:
        df = pd.read_sql_table(table_name, engine)
        load_table.cache[table_name] = df
    return load_table.cache[table_name]


def clean_and_cast_candidate_info(info):
    # 1. Cv_ResumeCompletenesScore to float
    try:
        info["Cv_ResumeCompletenesScore"] = float(info.get("Cv_ResumeCompletenesScore", 0))
    except Exception:
        info["Cv_ResumeCompletenesScore"] = 0.0

    # 2. cv_cvscore to int
    try:
        info["Cv_CvScore"] = int(float(info.get("Cv_CvScore", 0)))
    except Exception:
        info["Cv_CvScore"] = 0

    # 3. final_result to float
    try:
        info["final_result"] = float(info.get("final_result", 0))
    except Exception:
        info["final_result"] = 0.0

    # 4. cv_totalexperienceyears to float
    try:
        info["Cv_TotalExperienceYears"] = float(info.get("Cv_TotalExperienceYears", 0))
    except Exception:
        info["Cv_TotalExperienceYears"] = 0.0

    # 5. cv_lastworkingday to date (YYYY-MM-DD)
    try:
        val = info.get("Cv_LastWorkingDay", "")
        if val:
            info["Cv_LastWorkingDay"] = datetime.strptime(val, "%Y-%m-%d").date()
        else:
            info["Cv_LastWorkingDay"] = None
    except Exception:
        info["Cv_LastWorkingDay"] = None

    # 6. cv_graduationyear to year (int)
    try:
        val = info.get("Cv_GraduationYear", "")
        if val:
            info["Cv_GraduationYear"] = int(val)
        else:
            info["Cv_GraduationYear"] = None
    except Exception:
        info["Cv_GraduationYear"] = None

    # 7. cv_dateofbirth to date (YYYY-MM-DD)
    try:
        val = info.get("Cv_DateOfBirth", "")
        if val:
            info["Cv_DateOfBirth"] = datetime.strptime(val, "%Y-%m-%d").date()
        else:
            info["Cv_DateOfBirth"] = None
    except Exception:
        info["Cv_DateOfBirth"] = None

    # 8. cv_age to int
    try:
        info["cv_age"] = int(float(info.get("cv_age", 0)))
    except Exception:
        info["cv_age"] = 0

    return info