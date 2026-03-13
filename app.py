# ==============================
# IMPORTS
# ==============================
from flask import Flask, render_template, request, redirect, url_for, session, send_file, jsonify, flash, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from difflib import SequenceMatcher
from functools import wraps
from datetime import datetime
import pandas as pd
import mysql.connector
import os
import re
import uuid
from flask_login import LoginManager, login_user, login_required, logout_user, current_user, UserMixin
from flask_login import login_required, current_user
from flask import request, redirect, render_template, flash, url_for

# ==============================
# FLASK APP
# ==============================
app = Flask(__name__)
app.secret_key = "supersecretkey"

# ==============================
# MYSQL CONFIG
# ==============================
db_config = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "english_kedjom"
}

def get_db_connection():
    return mysql.connector.connect(**db_config)

# ==============================
# FLASK LOGIN SETUP
# ==============================
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

class User(UserMixin):
    def __init__(self, user_id, username, email, role, is_admin=False):
        self.id = user_id
        self.username = username
        self.email = email
        self.role = role
        self.is_admin = is_admin

@login_manager.user_loader
def load_user(user_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM users WHERE id=%s", (user_id,))
    user_data = cursor.fetchone()
    conn.close()
    if user_data:
        return User(user_data['id'], user_data['username'], user_data['email'], user_data.get('role','user'), user_data.get('is_admin',False))
    return None

# ==============================
# ADMIN DECORATOR
# ==============================
def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("login"))
        if not current_user.is_admin:
            return "Access Denied"
        return f(*args, **kwargs)
    return decorated_function

# ==============================
# LOAD TRANSLATION CSV
# ==============================
df = pd.read_csv("english_kedjom.csv")
quiz_data = []
for _, row in df.iterrows():
    quiz_data.append({
        "english": str(row['english']).strip(),
        "kedjom": str(row['kedjom']).strip()
    })

def load_translations():
    try:
        df = pd.read_csv("english_kedjom.csv")
        df.columns = df.columns.str.strip().str.lower()
        translation_dict = {}
        for _, row in df.iterrows():
            english = str(row["english"]).strip().lower()
            kedjom = str(row["kedjom"]).strip()
            english = re.sub(r"[^\w\s']", "", english)
            translation_dict[english] = kedjom
        return translation_dict
    except Exception as e:
        print("CSV error:", e)
        return {}

translation_dict = load_translations()

def similarity(a, b):
    return SequenceMatcher(None, a, b).ratio()

def suggest_similar_sentences(user_input, translation_dict, max_suggestions=5):
    suggestions = []
    user_words = set(user_input.split())
    for sentence in translation_dict.keys():
        sentence_words = set(sentence.split())
        common_words = user_words.intersection(sentence_words)
        word_score = len(common_words)
        fuzzy_score = similarity(user_input, sentence)
        total_score = (word_score * 2) + fuzzy_score
        if total_score > 0:
            suggestions.append((total_score, sentence, common_words))
    suggestions.sort(key=lambda x: x[0], reverse=True)
    return suggestions[:max_suggestions]

# ==============================
# INIT DATABASE (CREATE TABLES)
# ==============================
def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users(
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(100) UNIQUE,
            email VARCHAR(100),
            password VARCHAR(200),
            role VARCHAR(20) DEFAULT 'user',
            is_admin BOOLEAN DEFAULT FALSE,
            profile_image VARCHAR(255)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS history(
            id INT AUTO_INCREMENT PRIMARY KEY,
            english TEXT NOT NULL,
            kedjom TEXT NOT NULL,
            created_at DATETIME NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS messages(
            id INT AUTO_INCREMENT PRIMARY KEY,
            sender_id INT,
            receiver_id INT,
            message TEXT,
            audio_file VARCHAR(255),
            is_read BOOLEAN DEFAULT FALSE,
            time_sent TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feedback(
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT,
            email VARCHAR(100),
            message TEXT,
            admin_reply TEXT,
            status VARCHAR(20) DEFAULT 'pending',
            date_sent TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notifications(
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT,
            title VARCHAR(255),
            message TEXT,
            is_read BOOLEAN DEFAULT FALSE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS broadcasts(
            id INT AUTO_INCREMENT PRIMARY KEY,
            title VARCHAR(255),
            message TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    cursor.close()
    conn.close()

init_db()

# ==============================
# HOME PAGE / INDEX
# ==============================
@app.route("/", methods=["GET","POST"])
def index():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    translation = ""
    if request.method=="POST":
        english = request.form.get("english_text","").strip()
        if english:
            cleaned_input = re.sub(r"[^\w\s']", "", english.lower())
            translation = translation_dict.get(cleaned_input)
            if not translation:
                words = cleaned_input.split()
                translated_words = [translation_dict.get(w,f"[{w}]") for w in words]
                translation = " ".join(translated_words)
            cursor.execute("INSERT INTO history(english,kedjom,created_at) VALUES(%s,%s,%s)",(english,translation,datetime.now()))
            conn.commit()
    search_query = request.args.get("search","")
    if search_query:
        cursor.execute("SELECT * FROM history WHERE english LIKE %s OR kedjom LIKE %s ORDER BY created_at DESC",
                       ('%'+search_query+'%','%'+search_query+'%'))
    else:
        cursor.execute("SELECT * FROM history ORDER BY created_at DESC")
    history = cursor.fetchall()
    conn.close()
    return render_template("index.html", translation=translation, history=history, search_query=search_query, quiz_data=quiz_data)

# ==============================
# REGISTER
# ==============================
@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        username = request.form["username"]
        email = request.form["email"]
        password = generate_password_hash(request.form["password"])
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("INSERT INTO users(username,email,password) VALUES(%s,%s,%s)",(username,email,password))
            conn.commit()
            return redirect(url_for("login"))
        except:
            return "User already exists"
        finally:
            cursor.close()
            conn.close()
    return render_template("register.html")

# ==============================
# LOGIN
# ==============================
@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        username = request.form["username"]
        password = request.form["password"]
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE username=%s",(username,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()
        if user and check_password_hash(user["password"],password):
            login_user(User(user["id"],user["username"],user["email"],user.get("role","user"),user.get("is_admin",False)))
            session["user_id"]=user["id"]
            session["username"]=user["username"]
            session["role"]=user.get("role","user")
            return redirect(url_for("index"))
        else:
            return "Invalid credentials"
    return render_template("login.html")

# ==============================
# LOGOUT
# ==============================
@app.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("index"))

# ==============================
# CHAT PAGE + AUDIO
# ==============================
UPLOAD_FOLDER = 'static/uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

@app.route("/chat")
@login_required
def chat_page():
    return render_template("chat.html")

@app.route("/send_message", methods=["POST"])
@login_required
def send_message():
    user_id = session["user_id"]
    message = request.form.get("message", "").strip()
    if not message:
        return jsonify({"status":"error","message":"Empty message"})
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO messages(sender_id,receiver_id,message) VALUES(%s,%s,%s)", (user_id,0,message))
    conn.commit()
    conn.close()
    return jsonify({"status":"success"})

@app.route("/get_messages")
@login_required
def get_messages():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.*, u.username AS sender_name, u.profile_image
        FROM messages m
        JOIN users u ON m.sender_id = u.id
        ORDER BY m.time_sent ASC LIMIT 50
    """)
    messages = cursor.fetchall()
    conn.close()
    return jsonify(messages)

@app.route("/send_audio", methods=["POST"])
@login_required
def send_audio():
    if "audio_data" not in request.files:
        return jsonify({"status":"error","message":"No audio file"})
    file = request.files["audio_data"]
    if file.filename == "":
        return jsonify({"status":"error","message":"Empty file"})
    filename = str(uuid.uuid4()) + ".webm"
    file.save(os.path.join(UPLOAD_FOLDER, filename))
    user_id = session["user_id"]
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO messages(sender_id,receiver_id,audio_file) VALUES(%s,%s,%s)", (user_id,0,filename))
    conn.commit()
    conn.close()
    return jsonify({"status":"success", "file": filename})

@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

# ==============================
# FEEDBACK
# ==============================

# Send Feedback
# OPEN FEEDBACK PAGE
@app.route("/feedback")
@login_required
def feedback_page():
    return render_template("feedback.html")


# SEND FEEDBACK
@app.route("/send_feedback", methods=["POST"])
@login_required
def send_feedback():

    email = request.form["email"]
    message = request.form["message"]

    user_id = current_user.id

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute(
        "INSERT INTO feedback (user_id,email,message) VALUES (%s,%s,%s)",
        (user_id,email,message)
    )

    conn.commit()
    conn.close()

    flash("Feedback sent successfully!")

    return redirect("/feedback")
# ==============================
# NOTIFICATIONS
# ==============================
@app.route("/notifications_page")
@login_required
def notifications_page():
    return render_template("notifications.html")

# ==============================
# ADMIN PANEL
# ==============================
@app.route("/admin")
@admin_required
def admin_dashboard():
    return render_template("admin/dashboard.html")

@app.route("/admin/add_sentence", methods=["GET","POST"])
@admin_required
def admin_add_sentence():
    if request.method=="POST":
        english = request.form["english"]
        kedjom = request.form["kedjom"]
        df = pd.read_csv("english_kedjom.csv")
        df.loc[len(df)] = [english,kedjom]
        df.to_csv("english_kedjom.csv", index=False)
        global translation_dict
        translation_dict = load_translations()
        message="Sentence added successfully!"
        return render_template("admin/add_sentence.html", message=message)
    return render_template("admin/add_sentence.html", message="")

@app.route("/admin/users")
@admin_required
def admin_manage_users():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id, username, email, role FROM users")
    users = cursor.fetchall()
    conn.close()
    return render_template("manage_users.html", users=users)

@app.route("/admin/delete_user/<int:user_id>")
@admin_required
def admin_delete_user(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM users WHERE id=%s",(user_id,))
    conn.commit()
    conn.close()
    return redirect("/admin/users")

@app.route("/admin/make_admin/<int:user_id>")
@admin_required
def admin_make_admin(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET role='admin', is_admin=TRUE WHERE id=%s",(user_id,))
    conn.commit()
    conn.close()
    return redirect("/admin/users")

# ==============================
# SIDEBAR ROUTES (UNIQUE FUNCTION NAMES)
# ==============================
@app.route("/dashboard_page")
@login_required
def dashboard_page():
    return render_template("dashboard.html")

@app.route("/translate_page")
@login_required
def translate_page_sidebar():
    return render_template("translate.html")

@app.route("/dictionary_page")
@login_required
def dictionary_page():
    return render_template("dictionary.html")

@app.route("/learn_page")
@login_required
def learn_page():
    return render_template("learn.html")

@app.route("/phrasebook_page")
@login_required
def phrasebook_page():
    return render_template("phrasebook.html")

@app.route("/history_page")
@login_required
def history_page():
    return render_template("history.html")

@app.route("/saved_page")
@login_required
def saved_page():
    return render_template("saved.html")

@app.route("/profile_page")
@login_required
def profile_page():
    return render_template("profile.html")

@app.route("/settings_page")
@login_required
def settings_page():
    return render_template("settings.html")

@app.route("/about_page")
def about_page():
    return render_template("about.html")

@app.route("/support_page")
def support_page():
    return render_template("support.html")

import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)

# Secret key for sessions/login (optional but recommended)
app.config['SECRET_KEY'] = os.environ.get("SECRET_KEY", "devsecret")

# Database URL from Render environment variable
# Format: mysql+mysqlconnector://user:password@host:3306/dbname
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get("DATABASE_URL")
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Example route
@app.route('/')
def home():
    return "Kedjom Translator is live!"

if __name__ == "__main__":
    app.run(debug=True)

# ==============================
# RUN SERVER
# ==============================
if __name__=="__main__":
    port = int(os.environ.get("PORT",5000))
    app.run(host="0.0.0.0", port=port, debug=True)