import re
import datetime
import os
import shutil
import tempfile
from subprocess import CalledProcessError
from flask import Flask, request, render_template_string, send_file
from pymongo import MongoClient
from google import genai
import git  # GitPython package

app = Flask(__name__)

GOOGLE_API_KEY = "AIzaSyDPhDw68Y_heGxZhNZ72iaKQj9Kt7dWv4g"
client = genai.Client(api_key=GOOGLE_API_KEY)

MONGO_URI = "mongodb+srv://moks:moks123@cluster0.5klxbyb.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0"
client_mongo = MongoClient(MONGO_URI)
db = client_mongo['Task_upload']

HTML_FORM = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Validate Task Implementation</title>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/milligram/1.4.1/milligram.min.css" />
  <style>
    body {
      max-width: 600px;
      margin: 20px auto;
      padding: 20px;
      background-color: #f9f9f9;
      font-family: Arial, sans-serif;
    }
    h1 {
      text-align: center;
      color: #333;
    }
    form {
      background: #fff;
      padding: 20px;
      border-radius: 8px;
      box-shadow: 0 2px 4px rgba(0,0,0,0.1);
    }
    label {
      font-weight: bold;
    }
    input[type=text], input[type=submit] {
      width: 100%;
      padding: 10px;
      margin-top: 6px;
      margin-bottom: 20px;
      border: 1px solid #ccc;
      border-radius: 4px;
    }
    input[type=submit] {
      background-color: #007BFF;
      color: white;
      border: none;
      cursor: pointer;
    }
    input[type=submit]:hover {
      background-color: #0056b3;
    }
    pre {
      white-space: pre-wrap;
      background-color: #eee;
      padding: 12px;
      border-radius: 6px;
      overflow-x: auto;
    }
    p {
      font-size: 16px;
    }
  </style>
</head>
<body>
  <h1>Validate Task Implementation</h1>
  <form action="/validate" method="post">
    <label class="label">Role:</label><br>
    <input class="input" type="text" name="role" required value="{{ role if role else '' }}"><br>
    <label class="label">Task Name:</label><br>
    <input class="input" type="text" name="task_name" required value="{{ task_name if task_name else '' }}"><br>
    <label class="label">GitHub Repo Link:</label><br>
    <input class="input" type="text" name="github_link" required value="{{ github_link if github_link else '' }}"><br>
    <input class="button button-primary" type="submit" value="Validate">
  </form>
  {% if status %}
    <h2>Result:</h2>
    {% if status == 'success' %}
      <pre>{{ report }}</pre>
      <form method="get" action="{{ url_for('download_report') }}">
        <input type="hidden" name="filename" value="{{ filename }}">
        <input class="button" type="submit" value="Download Report">
      </form>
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
    text = re.sub(r'#+', '', text)  # Remove headings
    text = re.sub(r'^[-•]\s*', '', text, flags=re.MULTILINE)  # Remove bullets
    text = text.replace('\r', '')
    return text.strip()

def clone_repo(github_link):
    # Matches https://github.com/user/repo
    m = re.match(r'https://github.com/([^/]+)/([^/]+)', github_link)
    if not m:
        return None, "Invalid GitHub URL format"
    owner, repo = m.group(1), m.group(2)
    repo_url = f"https://github.com/{owner}/{repo}.git"
    temp_dir = tempfile.mkdtemp(prefix="repo_clone_")
    try:
        git.Repo.clone_from(repo_url, temp_dir)
        return temp_dir, None
    except Exception as e:
        shutil.rmtree(temp_dir)
        return None, f"Git clone failed: {str(e)}"

def get_all_py_files(repo_path):
    py_files = []
    for root, _, files in os.walk(repo_path):
        for file in files:
            if file.endswith(".py"):
                py_files.append(os.path.join(root, file))
    return py_files

def filter_files_by_needs_local(files, needs):
    keywords = set()
    for need in needs:
        tokens = re.findall(r'\b\w{3,}\b', need.lower())
        keywords.update(tokens)
    filtered = [f for f in files if any(kw in os.path.basename(f).lower() for kw in keywords)]
    return filtered if filtered else files

@app.route('/', methods=['GET'])
def home():
    return render_template_string(HTML_FORM, status=None)

@app.route('/validate', methods=['POST'])
def validate():
    role = request.form.get('role')
    task_name = request.form.get('task_name')
    github_link = request.form.get('github_link')
    if not (role and task_name and github_link):
        return render_template_string(HTML_FORM, status='error', error='Missing required fields',
                                      role=role, task_name=task_name, github_link=github_link)

    collection = db[role]
    doc = collection.find_one({'task_name': task_name})
    if not doc or not doc.get('needs'):
        return render_template_string(HTML_FORM, status='error', error='No needs found in database for these details.',
                                      role=role, task_name=task_name, github_link=github_link)
    needs = doc['needs']

    # Clone repo
    repo_path, error = clone_repo(github_link)
    if error:
        return render_template_string(HTML_FORM, status='error', error=error,
                                      role=role, task_name=task_name, github_link=github_link)
    try:
        # Get .py files recursively
        py_files = get_all_py_files(repo_path)
        if not py_files:
            return render_template_string(HTML_FORM, status='error', error='No Python files found in the cloned repo.',
                                          role=role, task_name=task_name, github_link=github_link)

        selected_files = filter_files_by_needs_local(py_files, needs)
        file_summaries = []
        for file_path in selected_files:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read(1500)
            except Exception:
                content = ""
            filename = os.path.relpath(file_path, repo_path)
            file_summaries.append(f"Filename: {filename}\n---\n{content}\n---")

        needs_content = '\n'.join(needs)
        code_content = '\n\n'.join(file_summaries)

        prompt = (
            "You are acting as a technical evaluator for a coding assignment. look into the code files in the provided GitHub repository and compare them against the specified functional needs for a given task.\n\n"
            "You are given two inputs: (1) a list of functional needs for a task, and (2) code snippets "
            "from a GitHub repository submitted as a solution.\n\n"
            "Your job:\n"
            "1. For each need, explicitly state whether it is fully implemented, partially implemented, or missing in the code.\n"
            "2. If implemented, briefly comment on correctness and quality (e.g., good use of libraries, possible bugs, incomplete edge cases).\n"
            "3. If partially implemented or missing, clearly state what is lacking.\n"
            "4. End with a short overall evaluation (1 or 2 sentences) summarizing completeness and quality of the solution.\n\n"
            "Guidelines:\n"
            "- give the response in stratured format"
            "- Use short points instead of long paragraphs. Highlight important keywords using **bold** or *italic*.\n"
            "- Keep findings short and to the point (like a checklist with reasons).\n"
            "- Do not restate the full code or needs, just analyze them.\n\n"
            f"\n\n--- NEEDS ---\n{needs_content}\n\n--- CODE FILES ---\n{code_content}\n"
        )

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[prompt]
        )
        report = clean_text(response.text)

        filename = f"validation_report_{role}_{task_name}_{datetime.datetime.utcnow().strftime('%Y%m%d%H%M%S')}.txt"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(report)

        return render_template_string(
            HTML_FORM,
            status='success',
            report=report,
            filename=filename,
            role=role,
            task_name=task_name,
            github_link=github_link
        )
    finally:
        shutil.rmtree(repo_path, ignore_errors=True)

@app.route('/download_report', methods=['GET'])
def download_report():
    filename = request.args.get('filename')
    if filename and os.path.exists(filename):
        return send_file(filename, as_attachment=True)
    return "File not found.", 404

if __name__ == "__main__":
    app.run(debug=True)
