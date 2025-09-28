from flask import Flask, jsonify, request
from pymongo import MongoClient

app = Flask(__name__)

# -------------------------------
# MongoDB
# -------------------------------
client = MongoClient("mongodb://localhost:27017/")
db = client["myDB"]

def _first_existing_collection(candidates):
    """Return the first collection that exists; fall back to the first name."""
    existing = db.list_collection_names()
    for name in candidates:
        if name in existing:
            return db[name]
    return db[candidates[0]]

# Heuristics: support your likely names without changing current writers
COLL = {
    "master":              _first_existing_collection(["customer_master", "master"]),
    "retail_master":       _first_existing_collection(["retail_master", "Retails", "retail"]),
    "trade_master":        _first_existing_collection(["trade_master", "trades", "trade"]),
    "xml_master":          _first_existing_collection(["xml_master", "xml", "xml_data"]),
    "transactions_master": _first_existing_collection(["transactions_master"]),  # 👈 Added
}

# -------------------------------
# Normalizers
# -------------------------------
def _get_id(doc):
    for k in [
        "Customer_ID", "CustomerID", "customer_id", "cust_id",
        "Customer Id", "CustomerId", "Customer id"
    ]:
        if k in doc and doc[k] not in (None, "", []):
            return str(doc[k])
    return None

def _get_name(doc):
    for k in ["Name", "CustomerName", "FullName", "name"]:
        if k in doc and doc[k]:
            return str(doc[k])
    return None

def _get_email(doc):
    for k in ["Email", "email", "CustomerEmail"]:
        if k in doc and doc[k]:
            return str(doc[k])
    return None

def _get_phone(doc):
    for k in ["Phone", "phone", "Mobile", "ContactNumber", "Contact"]:
        if k in doc and doc[k]:
            return str(doc[k])
    return None

def _strip_mongo(doc):
    d = dict(doc)
    d.pop("_id", None)
    return d

def _contacts_view(doc):
    return {
        "Customer_ID": _get_id(doc),
        "Name": _get_name(doc),
        "Email": _get_email(doc),
        "Phone": _get_phone(doc),
    }

# -------------------------------
# Helpers
# -------------------------------
def _fetch_all(coll_key, limit=100, skip=0, fields=None):
    coll = COLL[coll_key]
    projection = None
    if fields:
        projection = {f: 1 for f in fields}
        projection["_id"] = 0
    cursor = coll.find({}, projection).skip(skip).limit(limit)
    return [_strip_mongo(x) for x in cursor]

def _fetch_by_id(coll_key, customer_id):
    coll = COLL[coll_key]
    field_map = {
        "master": "Customer_ID",
        "retail_master": "Customer_ID",
        "trade_master": "CustomerID",
        "xml_master": "CUST_ID",
        "transactions_master": "Customer id",  # 👈 Mapping for transactions
    }
    field = field_map.get(coll_key, "Customer_ID")
    query = {field: customer_id}
    return [_strip_mongo(x) for x in coll.find(query)]

def _fetch_ids(coll_key):
    coll = COLL[coll_key]
    ids = []
    for doc in coll.find({}, {
        "Customer_ID": 1, "CustomerID": 1, "customer_id": 1,
        "cust_id": 1, "Customer Id": 1, "CustomerId": 1, "Customer id": 1
    }):
        cid = _get_id(doc)
        if cid:
            ids.append(cid)
    seen, uniq = set(), []
    for x in ids:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq

def _fetch_contacts(coll_key):
    coll = COLL[coll_key]
    out = []
    for doc in coll.find({}, {
        "Name": 1, "CustomerName": 1, "FullName": 1, "name": 1,
        "Email": 1, "email": 1, "CustomerEmail": 1,
        "Phone": 1, "phone": 1, "Mobile": 1, "ContactNumber": 1, "Contact": 1,
        "Customer_ID": 1, "CustomerID": 1, "customer_id": 1,
        "cust_id": 1, "Customer Id": 1, "CustomerId": 1, "Customer id": 1
    }):
        out.append(_contacts_view(doc))
    seen, uniq = set(), []
    for r in out:
        cid = r.get("Customer_ID")
        key = cid or f"__row_{len(uniq)}"
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    return uniq

# -------------------------------
# Routes
# -------------------------------
@app.get("/<coll_key>/all")
def get_all(coll_key):
    if coll_key not in COLL:
        return jsonify({"error": f"Unknown collection '{coll_key}'"}), 404
    try:
        limit = int(request.args.get("limit", 100))
        skip = int(request.args.get("skip", 0))
    except ValueError:
        return jsonify({"error": "limit/skip must be integers"}), 400
    fields_param = request.args.get("fields")
    fields = fields_param.split(",") if fields_param else None
    docs = _fetch_all(coll_key, limit=limit, skip=skip, fields=fields)
    return jsonify({"count": len(docs), "limit": limit, "skip": skip, "results": docs})

@app.get("/<coll_key>/by-id/<customer_id>")
def get_by_id(coll_key, customer_id):
    if coll_key not in COLL:
        return jsonify({"error": f"Unknown collection '{coll_key}'"}), 404
    return jsonify(_fetch_by_id(coll_key, customer_id))

@app.get("/<coll_key>/ids")
def get_ids(coll_key):
    if coll_key not in COLL:
        return jsonify({"error": f"Unknown collection '{coll_key}'"}), 404
    return jsonify(_fetch_ids(coll_key))

@app.get("/<coll_key>/contacts")
def get_contacts(coll_key):
    if coll_key not in COLL:
        return jsonify({"error": f"Unknown collection '{coll_key}'"}), 404
    return jsonify(_fetch_contacts(coll_key))

@app.get("/all-data/<customer_id>")
def get_all_data_for_customer(customer_id):
    """Fetch all unique documents across all collections for a given customer ID."""
    customer_id = str(customer_id).strip()
    try:
        customer_id_int = int(customer_id)
        customer_id_float = float(customer_id)
    except ValueError:
        customer_id_int, customer_id_float = None, None

    field_map = {
        "master": "Customer_ID",
        "retail_master": "Customer_ID",
        "trade_master": "CustomerID",
        "xml_master": "CUST_ID",
        "transactions_master": "Customer id",  # 👈 Added
    }

    result = {}
    for coll_key, coll in COLL.items():
        field = field_map.get(coll_key)
        if not field:
            result[coll_key] = []
            continue
        or_conditions = [{field: customer_id}]
        if customer_id_int is not None:
            or_conditions.append({field: customer_id_int})
        if customer_id_float is not None:
            or_conditions.append({field: customer_id_float})
        query = {"$or": or_conditions}
        docs = [_strip_mongo(x) for x in coll.find(query)]
        # Deduplicate
        seen, unique_docs = set(), []
        for d in docs:
            sig = str(sorted(d.items()))
            if sig not in seen:
                seen.add(sig)
                unique_docs.append(d)
        result[coll_key] = unique_docs

    return jsonify({"customer_id": customer_id, "sources": result})

@app.get("/health")
def health():
    return {"ok": "customer api running", "collections": list(COLL.keys())}

if __name__ == "__main__":
    app.run(debug=True)
