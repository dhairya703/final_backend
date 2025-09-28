from pymongo import MongoClient
import pandas as pd

client = MongoClient("mongodb://localhost:27017/")
db = client["myDB"]

# Example for CSV
file_paths = ["08cb5b31.csv", "9feb4642.csv", "87697d52.csv"]
collections = ["Retails","UPI","Credit_card_trans"]

for path, col_name in zip(file_paths, collections):
    df = pd.read_csv(path)
    db[col_name].insert_many(df.to_dict('records'))
print("files uploaded")