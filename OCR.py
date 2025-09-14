from utils import clean_and_cast_candidate_info , load_table, engine

from sqlalchemy.exc import SQLAlchemyError
from pdf_utils import extract_text_from_docx, extract_text_from_pdf, fallback_extract_text

from sqlalchemy import create_engine, text
from fastapi import FastAPI, File, UploadFile, HTTPException, Form


from llm_utils import extract_information_from_text, recommend_job_ids, extract_finscore_from_text # Import extract_finscore_from_text
import fitz  # PyMuPDF
from fastapi.middleware.cors import CORSMiddleware
from docx import Document
import os
import json
from dotenv import load_dotenv
from pprint import pprint
import logging
import requests
from datetime import datetime
import pandas as pd
from typing import Optional

# Load environment variables
load_dotenv()

app = FastAPI()

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Gemini client

# Setup logging
logging.basicConfig(level=logging.INFO)

@app.post("/extract_resume_info/")
async def extract_resume_info(
    file: UploadFile = File(...),
    cv_source: str = Form(...),
    upload_to_db: bool = Form(False),
    mobile_number: Optional[str] = Form(None),
    associate_mobile_number: Optional[str] = Form(None),  # <-- Optional field
    resume_link: Optional[str] = Form(None)               # <-- NEW param
):
    """API endpoint to upload and extract resume information."""
    if file.content_type == "application/pdf":
        resume_text = extract_text_from_pdf(file.file)
    elif file.content_type in ["application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword"]:
        resume_text = extract_text_from_docx(file.file)
    else:
        raise HTTPException(status_code=400, detail="Unsupported file format. Use PDF or DOCX.")
    print(f"Extracted text : {resume_text}")

    parsing_status = False
    extracted_info = None
    try:
        extracted_info = extract_information_from_text(resume_text)
        parsing_status = bool(extracted_info and isinstance(extracted_info, dict))
    except Exception as e:
        parsing_status = False

    if not parsing_status:
        raise HTTPException(status_code=500, detail="Failed to extract information from resume.")

    # Add/overwrite the required fields
    extracted_info["Cv_Source"] = cv_source
    extracted_info["Cv_ParsingStatus"] = parsing_status
    extracted_info["Cv_ParsingTimestamp"] = datetime.now().isoformat()
    extracted_info["Cv_OriginalFileName"] = file.filename
    if mobile_number:
        extracted_info["mobile_number"] = mobile_number
    if associate_mobile_number:
        extracted_info["associate_mobile"] = associate_mobile_number  # <-- Add to extracted_info

    extracted_info["Cv_RelevantJdIds"] = recommend_job_ids(extracted_info)
    extracted_info = clean_and_cast_candidate_info(extracted_info)

    # Extract FinScore
    finscore_info = extract_finscore_from_text(resume_text)
    extracted_info["cv_summary"] = finscore_info  # Add FinScore to extracted_info

    fields_to_fill = [
    "username", "gender", "employed", "current_company", "sales_experience",
    "work_experience", "current_location", "current_salary", "jobrole", "companyname",
    "location_code", "age", "destination"  # Added destination
]

    fields_to_fill_associate = [
    "username", "gender", "employed", "current_company", "sales_experience",
    "work_experience", "current_location", "current_salary", "jobrole", "companyname",
    "location_code", "age", "mobile_number", "destination"  # Added destination
]

    # Create a field mapping for non-standard names
    field_mapping = {
    "destination": "cv_currentdesignation"  # Maps destination to cv_currentdesignation
}

    # Insert or update into DB if requested
    if upload_to_db and mobile_number:
        try:
            with engine.begin() as conn:
                # --- Candidates Table ---
                candidate_data = {
                    "username": extracted_info.get("cv_username", ""),
                    "mobile_number": mobile_number,
                    "current_location": extracted_info.get("cv_location_city", ""),
                    "status": "PENDING",
                    "jobrole": extracted_info.get("cv_jobrole", ""),
                    "companyname": extracted_info.get("cv_companyname", ""),
                    "location": extracted_info.get("cv_location_city", ""),
                    "salary": extracted_info.get("cv_current_salary", ""),
                    "associate_id": 1,
                    "associate_name": "Harsh",
                    "associate_mobile": "8104748399"
                }

                # Check if candidate exists
                candidate_row = conn.execute(
                    text("SELECT user_id FROM candidates WHERE mobile_number = :mobile_number"),
                    {"mobile_number": mobile_number}
                ).mappings().fetchone()

                if candidate_row:
                    # Update candidate row
                    set_clause = ", ".join([f"{col} = :{col}" for col in candidate_data.keys()])
                    candidate_data["user_id"] = candidate_row["user_id"]
                    sql = f"UPDATE candidates SET {set_clause} WHERE mobile_number = :mobile_number"
                    conn.execute(text(sql), candidate_data)
                    user_id = candidate_row["user_id"]
                else:
                    # Insert new candidate row
                    insert_cols = ", ".join(candidate_data.keys())
                    insert_vals = ", ".join([f":{col}" for col in candidate_data.keys()])
                    sql = f"INSERT INTO candidates ({insert_cols}) VALUES ({insert_vals})"
                    result = conn.execute(text(sql), candidate_data)
                    user_id = result.lastrowid

                # --- Candidate Details Table ---
                # Prepare details data
                details_data = extracted_info.copy()
                details_data["user_id"] = user_id
                details_data["associate_id"] = 1
                details_data["associate_name"] = "Harsh"
                details_data["associate_mobile"] = "8104748399"
                details_data["cv_summary"] = finscore_info
                if resume_link is not None:
                    details_data["resume"] = resume_link      # <-- ensure resume column set

                # Check if candidate_details exists
                details_row = conn.execute(
                    text("SELECT * FROM candidate_details WHERE mobile_number = :mobile_number"),
                    {"mobile_number": mobile_number}
                ).mappings().fetchone()

                if details_row:
                    # Fill empty non-cv_ fields from cv_ fields
                    for field in fields_to_fill:
                        # Get the correct cv_ field name (handle special cases)
                        cv_field = field_mapping.get(field, f"cv_{field}")
                        val = details_data.get(cv_field, None)
                        if val not in [None, ""]:
                            details_data[field] = val
                    # Always update cv_ fields
                    for field in fields_to_fill:
                        cv_field = f"cv_{field}"
                        val = details_data.get(cv_field, None)
                        if val not in [None, ""]:
                            details_data[cv_field] = val
                    # Build update statement
                    set_clause = ", ".join([f"{col} = :{col}" for col in details_data.keys()])
                    details_data["mobile_number"] = mobile_number
                    sql = f"UPDATE candidate_details SET {set_clause} WHERE mobile_number = :mobile_number"
                    conn.execute(text(sql), details_data)
                else:
                    # Fill non-cv_ fields for new row
                    for field in fields_to_fill:
                        # Get the correct cv_ field name (handle special cases)
                        cv_field = field_mapping.get(field, f"cv_{field}")
                        val = details_data.get(cv_field, None)
                        if val not in [None, ""]:
                            details_data[field] = val
                    if resume_link is not None:
                        details_data["resume"] = resume_link  # set for new insert
                    # Insert new candidate_details row
                    table_cols = pd.read_sql("SELECT * FROM candidate_details LIMIT 1", engine).columns.tolist()
                    df = pd.DataFrame([details_data])
                    df = df[[col for col in df.columns if col in table_cols]]
                    df.to_sql("candidate_details", engine, if_exists="append", index=False)

        except SQLAlchemyError as e:
            logging.error(f"DB insert/update error: {e}")
            raise HTTPException(status_code=500, detail="Failed to insert/update candidate details into DB.")
        
    if upload_to_db and associate_mobile_number:
        try:
            with engine.begin() as conn:
                # --- Get associate info ---
                associate_row = conn.execute(
                    text("SELECT associate_id, username FROM associate WHERE mobile_number = :mobile_number"),
                    {"mobile_number": associate_mobile_number}
                ).mappings().fetchone()
                if not associate_row:
                    raise HTTPException(status_code=404, detail="Associate not found.")

                associate_id = associate_row["associate_id"]
                associate_name = associate_row["username"]

                candidate_mobile = extracted_info.get("cv_mobile_number", "").strip()

                if not candidate_mobile:
                    raise HTTPException(status_code=400, detail="cv_mobile_number missing in resume data.")

                # 1. Check conflict: same mobile already referred by DIFFERENT associate -> block
                conflict = conn.execute(
                    text("""
                        SELECT 1 FROM candidates
                        WHERE mobile_number = :mobile AND associate_mobile IS NOT NULL
                          AND associate_mobile <> :assoc_mobile
                        LIMIT 1
                    """),
                    {"mobile": candidate_mobile, "assoc_mobile": associate_mobile_number}
                ).fetchone()

                if conflict:
                    return {"cv_summary": "This candidate is already referred"}

                # 2. Check if candidate already exists for THIS associate
                existing_candidate = conn.execute(
                    text("""
                        SELECT user_id FROM candidates
                        WHERE mobile_number = :mobile AND associate_mobile = :assoc_mobile
                        LIMIT 1
                    """),
                    {"mobile": candidate_mobile, "assoc_mobile": associate_mobile_number}
                ).mappings().fetchone()

                candidate_data = {
                    "username": extracted_info.get("cv_username", ""),
                    "mobile_number": candidate_mobile,
                    "current_location": extracted_info.get("cv_location_city", ""),
                    "status": "PENDING",
                    "jobrole": extracted_info.get("cv_jobrole", ""),
                    "companyname": extracted_info.get("cv_companyname", ""),
                    "location": extracted_info.get("cv_location_city", ""),
                    "salary": extracted_info.get("cv_current_salary", ""),
                    "associate_id": associate_id,
                    "associate_name": associate_name,
                    "associate_mobile": associate_mobile_number
                }

                if existing_candidate:
                    # UPDATE candidate row
                    set_clause = ", ".join([f"{col} = :{col}" for col in candidate_data.keys()])
                    candidate_data["user_id"] = existing_candidate["user_id"]
                    upd_sql = f"UPDATE candidates SET {set_clause} WHERE user_id = :user_id"
                    conn.execute(text(upd_sql), candidate_data)
                    user_id = existing_candidate["user_id"]
                else:
                    # INSERT new candidate row
                    insert_cols = ", ".join(candidate_data.keys())
                    insert_vals = ", ".join([f":{col}" for col in candidate_data.keys()])
                    ins_sql = f"INSERT INTO candidates ({insert_cols}) VALUES ({insert_vals})"
                    result = conn.execute(text(ins_sql), candidate_data)
                    user_id = result.lastrowid

                # --- Candidate Details Table ---
                details_data = extracted_info.copy()
                details_data["user_id"] = user_id
                details_data["associate_id"] = associate_id
                details_data["associate_name"] = associate_name
                details_data["associate_mobile"] = associate_mobile_number
                details_data["cv_summary"] = finscore_info
                if resume_link is not None:
                    details_data["resume"] = resume_link

                # Check existing details for SAME associate (by mobile + associate_mobile)
                existing_details = conn.execute(
                    text("""
                        SELECT * FROM candidate_details
                        WHERE mobile_number = :mobile AND associate_mobile = :assoc_mobile
                        LIMIT 1
                    """),
                    {"mobile": candidate_mobile, "assoc_mobile": associate_mobile_number}
                ).mappings().fetchone()

                if existing_details:
                    # Fill empty non-cv_ fields
                    for field in fields_to_fill_associate:
                        # Get the correct cv_ field name (handle special cases)
                        cv_field = field_mapping.get(field, f"cv_{field}")
                        val = details_data.get(cv_field)
                        if val not in [None, ""]:
                            details_data[field] = val
                    # Always refresh cv_ fields
                    for field in fields_to_fill_associate:
                        cv_field = f"cv_{field}"
                        val = details_data.get(cv_field)
                        if val not in [None, ""]:
                            details_data[cv_field] = val
                    details_data["mobile_number"] = candidate_mobile
                    set_clause = ", ".join([f"{col} = :{col}" for col in details_data.keys()])
                    upd_details_sql = f"""
                        UPDATE candidate_details
                        SET {set_clause}
                        WHERE mobile_number = :mobile_number AND associate_mobile = :associate_mobile
                    """
                    conn.execute(text(upd_details_sql), details_data)
                else:
                    # New details row: backfill non-cv_ fields
                    for field in fields_to_fill_associate:
                        # Get the correct cv_ field name (handle special cases)
                        cv_field = field_mapping.get(field, f"cv_{field}")
                        val = details_data.get(cv_field)
                        if val not in [None, ""]:
                            details_data[field] = val
                    details_data["mobile_number"] = candidate_mobile
                    table_cols = pd.read_sql("SELECT * FROM candidate_details LIMIT 1", engine).columns.tolist()
                    df = pd.DataFrame([details_data])
                    df = df[[col for col in df.columns if col in table_cols]]
                    df.to_sql("candidate_details", engine, if_exists="append", index=False)

        except SQLAlchemyError as e:
            logging.error(f"DB insert/update error: {e}")
            raise HTTPException(status_code=500, detail="Failed to insert/update candidate details into DB.")    
       

    
    return extracted_info  # Directly return JSON response



if __name__ == "__main__":
    import uvicorn
    uvicorn.run("OCR:app", host="0.0.0.0", port=8000, reload=True)
