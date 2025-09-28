from flask import Flask, request, jsonify
from pymongo import MongoClient
import pandas as pd
import re
import PyPDF2
import io
import datetime
import math

app = Flask(__name__)

# -------------------------------
# MongoDB Setup
# -------------------------------
client = MongoClient("mongodb://localhost:27017/")
db = client["myDB"]
trade_master_collection = db["trade_master"]
trade_error_collection = db["trade_errors"]

# -------------------------------
# PDF Helpers
# -------------------------------
def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract text from a PDF (given as bytes)."""
    full_text = ""
    try:
        pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))
        for page in pdf_reader.pages:
            full_text += page.extract_text() + "\n"
    except Exception as e:
        raise ValueError(f"PDF extraction failed: {e}")
    return full_text

def parse_trade_data(pdf_text: str) -> pd.DataFrame:
    """Clean, parse, and extract tabular trade data from raw PDF text."""
    headers = [
        'TradeID', 'TradeDate', 'Instrument', 'Symbol', 'TradeType',
        'Quantity', 'Price', 'CustomerID', 'TradeValue', 'Fee',
        'NetValue', 'PnL', 'SettlementDate', 'RiskCategory'
    ]

    lines = pdf_text.strip().split('\n')
    all_rows = []

    token_pattern = re.compile(r"(\d{1,2}/\d{1,2}/\d{4}|[A-Za-z]+|-?\d+\.?\d*[\d,.:]*\d*)")
    date_pattern = re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")
    instrument_types = {'Crypto', 'Derivative', 'FX', 'Bond', 'Stock', 'Crypta'}

    for line in lines:
        if not line.strip() or '"TradelD' in line:
            continue

        # Clean line
        line = line.replace('"', '')
        line = re.sub(r'(\d+\.\d+)(-)', r'\1 \2', line)
        line = re.sub(r'(\d+)[:](\d+)', r'\1.\2', line)
        line = re.sub(r'(\d+)[,](\d+)', r'\1.\2', line)

        tokens = token_pattern.findall(line)
        if len(tokens) < 10:
            continue

        trade_date, instrument = None, None
        if len(tokens) > 2:
            item1, item2 = tokens[1], tokens[2]

            if date_pattern.match(item1) and item2 in instrument_types:
                trade_date, instrument = item1, item2
                del tokens[1:3]
            elif item1 in instrument_types and date_pattern.match(item2):
                instrument, trade_date = item1, item2
                del tokens[1:3]
            elif date_pattern.match(item1) and item2 not in instrument_types:
                trade_date, instrument = item1, "Unknown"
                del tokens[1]

        tokens.insert(1, trade_date)
        tokens.insert(2, instrument)
        all_rows.append(tokens)

    # Build DataFrame
    df = pd.DataFrame(all_rows)
    if df.shape[1] > len(headers):
        df = df.iloc[:, :len(headers)]
    df.columns = headers[:df.shape[1]]

    # Drop junk rows
    df = df[df['TradeID'] != 'TradeID']
    df = df.dropna(subset=['TradeDate', 'SettlementDate'])
    df = df.reset_index(drop=True)

    # Convert datatypes
    numeric_cols = ['Quantity', 'Price', 'CustomerID', 'TradeValue', 'Fee', 'NetValue', 'PnL']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

    for col in ['TradeDate', 'SettlementDate']:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors='coerce', dayfirst=True)

    return df

def sanitize_for_mongo(record: dict) -> dict:
    """Convert pandas/NumPy types into plain Python types that MongoDB accepts."""
    clean = {}
    for k, v in record.items():
        if pd.isna(v):  # catches NaN, NaT
            clean[k] = None
        elif isinstance(v, pd.Timestamp):
            clean[k] = v.to_pydatetime()
        elif isinstance(v, (pd.Int64Dtype, pd.Series)):
            clean[k] = int(v)
        elif isinstance(v, (pd.Float64Dtype, float)) and (math.isnan(v) if isinstance(v, float) else False):
            clean[k] = None
        else:
            clean[k] = v
    return clean


# -------------------------------
# Upload PDF API
# -------------------------------
@app.route("/upload-trade-pdf", methods=["POST"])
def upload_trade_pdf():
    if 'file' not in request.files:
        return jsonify({"error": "No file part"}), 400
    up = request.files['file']
    if up.filename == '':
        return jsonify({"error": "No file selected"}), 400
    if not up.filename.lower().endswith(".pdf"):
        return jsonify({"error": "Only PDF files allowed"}), 415

    try:
        file_bytes = up.read()
        raw_text = extract_text_from_pdf(file_bytes)
        trade_df = parse_trade_data(raw_text)
    except Exception as e:
        return jsonify({"error": str(e)}), 422

    # Split valid/error
    error_mask = trade_df["TradeDate"].isnull() | trade_df["SettlementDate"].isnull()
    error_df = trade_df[error_mask].copy()
    valid_df = trade_df[~error_mask].copy()

    valid_records = [sanitize_for_mongo(r) for r in valid_df.to_dict(orient="records")]
    error_records = [sanitize_for_mongo(r) for r in error_df.to_dict(orient="records")]

    if valid_records:
        trade_master_collection.insert_many(valid_records, ordered=False)
    if error_records:
        trade_error_collection.insert_many(error_records, ordered=False)

    return jsonify({
        "filename": up.filename,
        "total_rows": int(trade_df.shape[0]),
        "valid_rows_inserted": len(valid_records),
        "error_rows": len(error_records),
        "columns": trade_df.columns.tolist()
    })


# -------------------------------
# Health Check
# -------------------------------
@app.get("/health")
def health():
    return {"ok": "trade pdf service running"}

# -------------------------------
# Run standalone
# -------------------------------
if __name__ == "__main__":
    app.run(debug=True)
