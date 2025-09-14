import os
import logging 
logging.basicConfig(level=logging.INFO)

from rapidfuzz import fuzz
from dotenv import load_dotenv
import json

import google.generativeai as genai
load_dotenv()

from fastapi import FastAPI, File, UploadFile, HTTPException, Form
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
from utils import load_table
from pprint import pprint
model = genai.GenerativeModel("gemini-2.0-flash-lite")
from datetime import datetime
# --- Load standard values from SQL tables instead of CSVs ---

products_df = load_table("products")
sub_products_df = load_table("sub_products")
departments_df = load_table("departments")
sub_departments_df = load_table("sub_departments")
specialization_df = load_table("products_specialization")
category_df = load_table("departments_category")
locations_df = load_table("locations")
job_df = load_table("job_id")

# Example: product name to code
products_dict = dict(zip(products_df["product_name"], products_df["product_id"]))
sub_products_dict = dict(zip(sub_products_df["sub_product_name"], sub_products_df["sub_product_id"]))
departments_dict = dict(zip(departments_df["department_name"], departments_df["department_id"]))
sub_departments_dict = dict(zip(sub_departments_df["sub_department_name"], sub_departments_df["sub_department_id"]))
specialization_dict = dict(zip(specialization_df["specialization"], specialization_df["specialization_id"]))
category_dict = dict(zip(category_df["category"], category_df["category_id"]))
locations_dict = {(row["area"], row["city"], row["state"]): row["id"] for _, row in locations_df.iterrows()}


def recommend_job_ids(extracted_info):
    try:
        if not extracted_info or not isinstance(extracted_info, dict):
            return None
        location = extracted_info.get("cv_location_city", "")
        if location is None:
            location = ""
        experience = float(extracted_info.get("cv_totalexperienceyears", "0") or 0)
        current_company = extracted_info.get("cv_current_company", "")
        current_company = current_company.lower() if isinstance(current_company, str) else ""
        candidate_jobrole = extracted_info.get("cv_jobrole", "")
        candidate_jobrole = candidate_jobrole.lower() if isinstance(candidate_jobrole, str) else ""

        # Filter jobs by active status
        jobs = job_df[job_df["job_status"].str.lower() == "active"]

        # Filter by location (ensure location is a string)
        jobs = jobs[jobs["location"].str.lower() == location.lower()]

        # Exclude current employer
        jobs = jobs[jobs["companyname"].str.lower() != current_company]

        # Fuzzy job title matching (threshold 60)
        def is_similar_title(job_title, candidate_title):
            return fuzz.partial_ratio(str(job_title).lower(), candidate_title) >= 60

        jobs = jobs[jobs["jobrole"].apply(lambda x: is_similar_title(x, candidate_jobrole))]

        # Check if jobs DataFrame is empty before accessing 'id'
        if jobs.empty:
            return None

        # Get up to 5 job IDs as strings
        job_ids = jobs["id"].astype(str).head(5).tolist()
        return ",".join(job_ids) if job_ids else 0
    except Exception as e:
        logging.error(f"Error in recommend_job_ids: {e}")
        return None
    
    
def extract_finscore_from_text(text):
    """Extract FinScore from resume text using Gemini API."""
    prompt = f"""
    Start your response with a summary in the following format, before sharing the score and comments:
    ──────────────────
    Candidate: [Candidate Name]  
    Resume Reviewed: [Today's Date]  
    FinScore™: ⭐ [Score] / 10
    Latest Company Name: [Latest Company Name]
    Latest Job Role: [Latest Job Role]
    Location: [Location]  
    ──────────────────

    You are a senior BFSI career advisor. Your task is to evaluate a candidate's CV and provide them with a **FinScore™** to help them understand their career fit for BFSI jobs.
    The FinScore ranges from 0 to 10, with higher scores indicating a better fit.

    Your response should be personalized and directly address the candidate, using a professional, respectful, and motivating tone.
    ### YOUR OUTPUT MUST INCLUDE:
    1. **FinScore™ (0 to 10)**:  Clearly state the candidate's FinScore.
    2. **One-line verdict**:  Provide a concise summary of the candidate's BFSI career potential.
    3. **Score breakdown across 7 categories**:  Show how the FinScore is calculated across the seven key areas.
    4. **Explanation for each category**:  Briefly explain the candidate's performance in each category.
    5. **Relevant suggestions for improvement (if score < 8)**:  Offer concrete steps the candidate can take to improve their FinScore and career prospects.
    ### USE THIS SCORING FRAMEWORK (Total: 100%) — divide the final score out of 10 accordingly:
    1. 🧭 **Total BFSI Experience** (30%)  
    - Years worked in BFSI companies (Banks, NBFCs, Insurance, Broking, Wealth, Fintech, etc.)  
    - More years = higher score
    2. 🔄 **Career Stability** (15%)  
    - Long-term stints in jobs (2+ years) = higher score  
    - Frequent job changes (<1 year) = lower score
    3. 🎯 **Role Relevance** (15%)  
    - Roles directly connected to BFSI: field sales, relationship mgmt, underwriting, collections, credit, claims, insurance, etc. = high score  
    - Generic or unrelated roles (back office, admin, etc.) = lower score
    4. 🕒 **Recency of BFSI Role** (10%)  
    - Still working in BFSI = full points  
    - Left BFSI recently = partial points  
    - Out of BFSI for 2+ years = lower score
    5. 🔁 **Industry Consistency** (10%)  
    - Entire career in BFSI = high  
    - Moved in/out of BFSI = lower  
    - Current industry not BFSI = even lower
    6. 📈 **Career Growth** (10%)  
    - Promotions or progression (e.g. RM ➝ Sr RM ➝ Area Manager) = high  
    - No movement or sideways = neutral  
    - Demotion or unclear growth = low
    7. 🎓 **Relevant Education / Certifications** (10%)  
    - Consider education **only if it supports the candidate’s past work experience**  
    - Suggest appropriate upskilling (e.g. IRDA for insurance profiles, AMFI/NISM for mutual fund/wealth, DRA for collections, MBA-Finance for bankers, etc.)  
    - Do NOT suggest generic education like CA, MBA, IRDA, unless clearly relevant  
    - If only 12th pass, mention that additional certifications will help improve score  
    - If already highly qualified (e.g. MBA + BFSI exp), skip education suggestion

    ### FORMAT YOUR RESPONSE LIKE THIS, SPEAKING DIRECTLY TO THE CANDIDATE:
    🏷️ **Your FinScore™: 7.2 / 10**
    📌 **Verdict**: You are a good BFSI candidate with moderate experience and scope for improvement.
    ---  
    📊 **Score Breakdown**:  
    1. Total BFSI Experience: 21/30 – You have 3.5 years of experience in NBFCs
    2. Career Stability: 9/15 – You've had 3 job changes in 4 years
    3. Role Relevance: 12/15 – You have experience in field sales & collections in LAP
    4. Recency: 10/10 – You are currently active in BFSI
    5. Industry Consistency: 7/10 – You had a short detour in EdTech
    6. Career Growth: 6/10 – You have not had a promotion in the last 2 years
    7. Education Fit: 5/10 – You are 12th pass only, with no formal certifications
    ---  
    💡 **Suggestions**:  
    - Try to stay 2+ years in your next BFSI job to show stability  
    - Take up a relevant certification like **DRA or IRDA** to boost your industry value  
    - Focus on growth into Senior RM/Team Lead roles in your product segment  
    ---  
    🔐 **Your FinScore™ helps recruiters assess your career readiness in finance roles. Improve it, and unlock more interviews.**
    ---

    Resume Text:
    {text}
    """

    response = model.generate_content(prompt)
    finscore_info = response.text.strip()

    return finscore_info

def map_standard_fields(extracted_info):
    # Map product text to code
    prod_txt = extracted_info.get("cv_products_text", "")
    extracted_info["cv_productscode"] = products_dict.get(prod_txt, "")
    # Map sub product text to code
    sub_prod_txt = extracted_info.get("cv_sub_products_text", "")
    extracted_info["cv_sub_productscode"] = sub_products_dict.get(sub_prod_txt, "")
    # Map department text to code
    dept_txt = extracted_info.get("cv_departments_text", "")
    extracted_info["cv_departmentscode"] = departments_dict.get(dept_txt, "")
    # Map sub department text to code
    sub_dept_txt = extracted_info.get("cv_sub_departments_text", "")
    extracted_info["cv_sub_departmentscode"] = sub_departments_dict.get(sub_dept_txt, "")
    # Map specialization text to code
    spec_txt = extracted_info.get("cv_specialization_text", "")
    extracted_info["cv_productspecializationcode"] = specialization_dict.get(spec_txt, "")
    # Map category text to code
    cat_txt = extracted_info.get("cv_category_text", "")
    extracted_info["cv_depatmentcategorycode"] = category_dict.get(cat_txt, "")

    # --- Improved Location Mapping Logic ---
    area = extracted_info.get("cv_location_area", "")
    city = extracted_info.get("cv_location_city", "")
    state = extracted_info.get("cv_location_state", "")

    location_code = ""

    # 1. Try to match by area (first occurrence)
    if area and isinstance(area, str) and area.strip():
        match = locations_df[locations_df["area"].str.lower() == area.strip().lower()]
        if not match.empty:
            location_code = str(match.iloc[0]["id"])
    # 2. If not found, try to match by city (first occurrence)
    if not location_code and city and isinstance(city, str) and city.strip():
        match = locations_df[locations_df["city"].str.lower() == city.strip().lower()]
        if not match.empty:
            location_code = str(match.iloc[0]["id"])
    # 3. If not found, try to match by state (first occurrence)
    if not location_code and state and isinstance(state, str) and state.strip():
        match = locations_df[locations_df["state"].str.lower() == state.strip().lower()]
        if not match.empty:
            location_code = str(match.iloc[0]["id"])

    extracted_info["cv_location_code"] = location_code

    # You can add similar mapping for relevantJdIds if you have a lookup
    return extracted_info



def extract_information_from_text(text):
    """Extract structured resume information using Gemini API."""
    current_date = datetime.now().strftime("%Y-%m-%d")
    prompt = f"""
    Extract the following information from the given resume text and return a valid JSON object.
    Use context. If no reliable value, leave the field blank.

    PHONE NUMBER RULE (model side – final strict cleaning happens server-side):
    - Provide cv_mobile_number as digits only, no country code, no special symbols like - or space, exactly 10 digits if present.
    - Do not fabricate numbers. If not clearly present, leave it blank.
    - Same rule for cv_alternatephone (must be different from cv_mobile_number).

    EMAIL EXTRACTION RULES (VERY IMPORTANT – do NOT skip if present):
    - Always attempt to extract the candidate's email address.
    - Search entire text: header, footer, contact blocks, signature lines.
    - Normalize obfuscated forms:
        Examples: john.doe [at] gmail [dot] com -> john.doe@gmail.com
                  raj-at-yahoo-dot-co-dot-in -> raj@yahoo.co.in
                  s_k123(at)outlook(dot)com -> s_k123@outlook.com
    - Accept only standard email pattern local@domain.tld (domain must contain at least one dot).
    - Lowercase the final value; strip trailing punctuation like , ; ) .
    - If multiple emails:
        1. Prefer a corporate / non-free domain (not gmail/outlook/yahoo/rediff) if present.
        2. Else take the first valid one in reading order.
    - Reject placeholders or invalid tokens (e.g., example@example.com, test@test.com) unless they clearly match candidate’s name context.
    - Do NOT invent an email if none is confidently found; return "".
    - Field name: cv_email
    - Return only one email (no lists).

    Example mappings (use only if clearly supported by text):
    - Products: set cv_products_text and cv_productscode
    - Sub products: cv_sub_products_text / cv_sub_productscode
    - Departments: cv_departments_text / cv_departmentscode
    - Sub departments: cv_sub_departments_text / cv_sub_departmentscode
    - Specialization: cv_specialization_text / cv_productspecializationcode
    - Category: cv_category_text / cv_depatmentcategorycode
    - Location: cv_location_area / cv_location_city / cv_location_state / cv_location_code

    Note: Infer city/state from area when possible.

    Field rules:
    - cv_gender: infer or leave blank.
    - cv_employed: 'yes' if current role marked Present, 'no' otherwise.
    - cv_current_company & cv_companyname: latest active company if employed.
    - cv_age: from DOB (preferred) else graduation year assuming age 22 at graduation (today {current_date}).
    - cv_totalexperienceyears: compute to today ({current_date}).
    - cv_cvscore: BFSI fit (0–10) via FinScore weighting.
    - cv_jobfitkeywords: keywords indicating role fit.
    - cv_possibleroles: plausible BFSI roles.
    - cv_isleadershiprole: true if any leadership titles.
    - cv_resumedcompletenessscore: resume completeness (0–10).
    - cv_relevantjdids: up to 5 job IDs (location + experience priority) exclude current employer.
    - final_result: 0 (weak) / 0.5 (average) / 1 (strong).

    Return a valid JSON object with these fields:
    {{
        "cv_username": "",
        "cv_mobile_number": "",
        "cv_gender": "",
        "cv_employed": "",
        "cv_current_company": "",
        "cv_sales_experience": "",
        "cv_work_experience": "",
        "cv_current_location": "",
        "cv_current_salary": "",
        "cv_jobrole": "",
        "cv_companyname": "",
        "cv_productscode": "",
        "cv_sub_productscode": "",
        "cv_departmentscode": "",
        "cv_sub_departmentscode": "",
        "cv_productspecializationcode": "",
        "cv_depatmentcategorycode": "",
        "cv_products_text": "",
        "cv_sub_products_text": "",
        "cv_specialization_text": "",
        "cv_departments_text": "",
        "cv_sub_departments_text": "",
        "cv_category_text": "",
        "cv_location_code": "",
        "cv_age": "",
        "cv_location_area": "",
        "cv_location_city": "",
        "cv_location_state": "",
        "cv_alternatephone": "",
        "cv_email": "",
        "cv_dateofbirth": "",
        "cv_preferredlocation": "",
        "cv_highestqualification": "",
        "cv_specialization": "",
        "cv_institutename": "",
        "cv_graduationyear": "",
        "cv_additionaldegrees": "",
        "cv_totalexperienceyears": "",
        "cv_currentcompany": "",
        "cv_currentdesignation": "",
        "cv_currentctc": "",
        "cv_expectedctc": "",
        "cv_noticeperiod": "",
        "cv_lastworkingday": "",
        "cv_pastcompanies": "",
        "cv_pastdesignations": "",
        "cv_pastdurations": "",
        "cv_bfsisectorexperience": "",
        "cv_productexpertise": "",
        "cv_technicalskills": "",
        "cv_regulatoryknowledge": "",
        "cv_domainkeywords": "",
        "cv_teamhandlingexperienceyesno": "",
        "cv_achievements": "",
        "cv_revenuehandled": "",
        "cv_targetachievement": "",
        "cv_certifications": "",
        "cv_languagesknown": "",
        "cv_linkedinurl": "",
        "cv_cvscore": "",
        "cv_jobfitkeywords": "",
        "cv_possibleroles": "",
        "cv_relevantjdids": "",
        "cv_isleadershiprole": "",
        "cv_locationmatchscore": "",
        "cv_resumecompletenesscore": "",
        "cv_source": "",
        "cv_parsingstatus": "",
        "cv_parsingtimestamp": "",
        "cv_originalfilename": "",
        "final_result": ""
    }}

    Resume Text:
    {text}

    Ensure the response is valid JSON (no extra commentary).
    """
    response = model.generate_content(prompt)
    pprint(response)
    extracted_info = response.text.strip()

    # Remove Markdown code block if present
    if extracted_info.startswith("```json"):
        extracted_info = extracted_info[len("```json"):].strip()
    if extracted_info.startswith("```"):
        extracted_info = extracted_info[len("```"):].strip()
    if extracted_info.endswith("```"):
        extracted_info = extracted_info[:-3].strip()

    try:
        info = json.loads(extracted_info)
        info = map_standard_fields(info)
        return info
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Invalid JSON format in response.")
