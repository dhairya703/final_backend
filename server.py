# server.py — integrates all existing Flask apps without changing their code
from flask import Flask, jsonify
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.serving import run_simple

# Import your existing modules (each defines its own `app`)
import transactions as transaction_app
import retail as retail_app
import master as master_app
import xmlupload as xml_app
import tradepdf as trade_app
import customer_api as customer_app
import transactions as transactions_app  
import preprocess as preprocess_app

# Root shell app (simple health route)
root = Flask(__name__)

@root.get("/")
def health():
    return jsonify(status="ok", apps=["/transaction", "/retail", "/master", "/xml"])

# Mount each existing Flask app at a distinct URL prefix
application = DispatcherMiddleware(
    root.wsgi_app,
    {
        "/transaction": transaction_app.app,
        "/retail": retail_app.app,
        "/master": master_app.app,
        "/xml": xml_app.app,
        "/trade": trade_app.app, 
        "/customer": customer_app.app,
        "/transactions": transactions_app.app,
        "/preprocess": preprocess_app.app
    },
)

if __name__ == "__main__":
    # Single process that serves ALL apps together
    run_simple("0.0.0.0", 5001, application, use_reloader=True, use_debugger=True, threaded=True)
