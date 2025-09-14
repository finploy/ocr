from docx import Document
from fastapi import FastAPI, File, UploadFile, HTTPException, Form
import fitz
import google.generativeai as genai
import os
import json
from dotenv import load_dotenv
from pprint import pprint
import logging
import requests
from datetime import datetime
import pandas as pd
from rapidfuzz import fuzz
from typing import Optional

logging.basicConfig(level=logging.INFO)

def fallback_extract_text(pdf_file):
    """
    Fallback method to extract text using PyPDF2 if RapidAPI fails
    Args:
        pdf_file: The uploaded PDF file
    Returns:
        str: Extracted text in a single line
    """
    try:
        import PyPDF2
        pdf_reader = PyPDF2.PdfReader(pdf_file)
        text = ""
        for page in pdf_reader.pages:
            text += page.extract_text()
        single_line_text = " ".join(text.split()).strip()
        logging.info("Text extracted using fallback_extract_text (PyPDF2).")
        return single_line_text
    except Exception as e:
        logging.error(f"Error in fallback text extraction: {str(e)}")
        return ""

import pytesseract
from PIL import Image
import io

def image_ocr_with_tesseract(pdf_file):
    """
    Render PDF pages as images and extract text using Tesseract OCR.
    Args:
        pdf_file: File-like object
    Returns:
        str: Combined text from all pages
    """
    try:
        pdf_file.seek(0)
        doc = fitz.open(stream=pdf_file.read(), filetype="pdf")
        extracted_text = ""
        for page_num in range(len(doc)):
            page = doc.load_page(page_num)
            pix = page.get_pixmap(dpi=300)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            text = pytesseract.image_to_string(img)
            extracted_text += text + "\n"
        return " ".join(extracted_text.split())
    except Exception as e:
        logging.error(f"Tesseract OCR failed: {e}")
        return ""


def extract_text_from_pdf(pdf_file):
    """
    Extract text from PDF using PyPDF2 as the main method.
    If PyPDF2 fails or returns empty, use Tesseract OCR as fallback.
    Args:
        pdf_file: The uploaded PDF file
    Returns:
        str: Extracted text in a single line with proper spacing
    """
    try:
        pdf_file.seek(0)
        text = fallback_extract_text(pdf_file)
        if text:
            return text
        else:
            logging.warning("PyPDF2 extraction returned empty, using Tesseract fallback.")
            pdf_file.seek(0)
            return image_ocr_with_tesseract(pdf_file)
    except Exception as e:
        logging.warning(f"Exception in PyPDF2 extraction: {str(e)}. Using Tesseract fallback.")
        pdf_file.seek(0)
        return image_ocr_with_tesseract(pdf_file)

def extract_text_from_docx(docx_file):
    """Extract text from a DOCX file."""
    try:
        doc = Document(docx_file)
        text = "\n".join([para.text for para in doc.paragraphs])
        return text
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error reading DOCX: {str(e)}")

