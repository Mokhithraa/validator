import re
import datetime
from flask import Flask, request, render_template_string
from google import genai
from google.genai import types
from pymongo import MongoClient
import certifi

# Flask app setup
app = Flask(__name__)

# MongoDB Atlas setup
MONGO_URI = "mongodb+srv://moks:moks123@cluster0.5klxbyb.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0"
client_mongo = MongoClient(MONGO_URI,tls=True,tlsCAFile=certifi.where())
db = client_mongo['Task_upload']

# Gemini API client setup
GOOGLE_API_KEY = "AIzaSyCrm2LTEAhi5lctNAuPntFhB0zUJ9Vai6k"
client = genai.Client(api_key=GOOGLE_API_KEY)

HTML_FORM = """
<!DOCTYPE html>
<html lang="en">
<head><title>Upload PDF and Role</title></head>
<body>
<h1>Upload PDF Document For a Task</h1>
<form action="/upload" method="post" enctype="multipart/form-data">
    <label>Role (collection):</label><br>
    <input type="text" name="role" required><br><br>
    <label>Task Name:</label><br>
    <input type="text" name="task_name" required><br><br>
    <label>PDF Document:</label><br>
    <input type="file" name="pdf" accept="application/pdf" required><br><br>
    <input type="submit" value="Upload and Extract Needs">
</form>
{% if status %}
    <h2>Result:</h2>
    {% if status == 'success' %}
        <p>Actual needs extracted:</p>
        <pre>{{ actual_needs }}</pre>
    {% else %}
        <p style="color:red;">{{ error }}</p>
    {% endif %}
{% endif %}
</body>
</html>
"""

def clean_text(text):
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'\*(.*?)\*', r'\1', text)
    text = re.sub(r'#+', '', text)  # Remove headings (## etc.)
    text = re.sub(r'^[-•]\s*', '', text, flags=re.MULTILINE)  # Remove bullets
    text = text.replace('\r', '')
    return text.strip()

@app.route('/', methods=['GET'])
def home():
    return render_template_string(HTML_FORM)

@app.route('/upload', methods=['POST'])
def upload_pdf():
    role = request.form.get('role')
    task_name = request.form.get('task_name')
    pdf_file = request.files.get('pdf')
    if not pdf_file or not role or not task_name:
        return render_template_string(HTML_FORM, status='error', error='Missing required fields')

    filename = pdf_file.filename
    pdf_bytes = pdf_file.read()
    prompt = (
        "Analyze the attached document and extract only the actual needs required from it as a clean, newline-separated list. "
        "Remove any markdown, bullets, or extra formatting. Do not include summary, explanations, or requirements. Just provide the list of actual needs."
    )
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[
            types.Part.from_bytes(data=pdf_bytes, mime_type='application/pdf'),
            prompt
        ]
    )
    text = response.text
    cleaned_text = clean_text(text)
    needs = [line.strip() for line in cleaned_text.split('\n') if line.strip()]

    # Each role gets its own collection
    collection = db[role]
    task_chunk = {
        "role": role,
        "task_name": task_name,
        "filename": filename,
        "timestamp": datetime.datetime.utcnow(),
        "needs": needs
    }
    collection.insert_one(task_chunk)

    return render_template_string(
        HTML_FORM,
        status='success',
        actual_needs='\n'.join(needs)
    )

if __name__ == "__main__":
    app.run(debug=True)
