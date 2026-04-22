import os
import urllib
import socket
import pyodbc
import sys
import secrets
import json
import re
import hashlib
import threading
import webbrowser
import time
from datetime import timedelta, datetime
from functools import wraps
from pathlib import Path

from flask import Flask, render_template, request, redirect, url_for, jsonify, session, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
import google.generativeai as genai

# ------------------------------- دعم التشغيل كملف تنفيذي (PyInstaller) -------------------------------
if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
    APP_DATA_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    APP_DATA_DIR = BASE_DIR

# ------------------------------- إعدادات التطبيق الأساسية -------------------------------
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', secrets.token_hex(32))
app.permanent_session_lifetime = timedelta(hours=2)

STATIC_ADMIN_PASSWORD_HASH = generate_password_hash("admin123")  # كلمة المرور الثابتة المشفرة (يمكن تغييرها لاحقًا)
# ------------------------------- قاعدة البيانات (SQL Server) -------------------------------
connection_string = (
    "DRIVER={ODBC Driver 17 for SQL Server};"
    "SERVER=.\\SQLEXPRESS;"
    "DATABASE=ComLabDB;"
    "Trusted_Connection=yes;"
    "TrustServerCertificate=yes;"
    "Encrypt=no;"
)
params = urllib.parse.quote_plus(connection_string)
app.config['SQLALCHEMY_DATABASE_URI'] = f"mssql+pyodbc:///?odbc_connect={params}"
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_size': 10,
    'pool_recycle': 3600,
    'pool_pre_ping': True,
}

db = SQLAlchemy(app)

# ------------------------------- نماذج البيانات (Models) -------------------------------
class Lab(db.Model):
    __tablename__ = 'comLab'
    Lab_ID = db.Column(db.Integer, primary_key=True, autoincrement=True)
    Lab_Name = db.Column(db.String(100), unique=True)
    Supervisor = db.Column(db.String(100))
    Computer_Count = db.Column(db.Integer)
    Number_of_seats = db.Column(db.Integer)
    Basic_Software = db.Column(db.Text)
    computer_error = db.Column(db.Text)
    Lab_Description = db.Column(db.Text)
    lab_code = db.Column(db.Integer, nullable=True)

class Subject(db.Model):
    __tablename__ = 'Subjects'
    Subject_ID = db.Column(db.Integer, primary_key=True, autoincrement=True)
    Subject_Name = db.Column(db.String(200))
    Stage = db.Column(db.Integer)
    Course = db.Column(db.Integer)
    Theory_Hours = db.Column(db.Integer)
    Practical_Hours = db.Column(db.Integer)
    Teacher_Name = db.Column(db.String(100))
    Practical_Teacher = db.Column(db.String(100))
    Lab_ID = db.Column(db.Integer, db.ForeignKey('comLab.Lab_ID'))

class Curriculum(db.Model):
    __tablename__ = 'ComputerDept_Curriculum'
    ID = db.Column(db.Integer, primary_key=True)
    Subject_Ar = db.Column(db.String(255), nullable=False)
    Subject_En = db.Column(db.String(255))
    Theoretical = db.Column(db.Integer, default=0)
    Practical = db.Column(db.Integer, default=0)
    Total_Units = db.Column(db.Integer)
    Subject_Level = db.Column(db.String(50))
    Teaching_Lang = db.Column(db.String(50))
    Instructor = db.Column(db.String(255))

class CoursePlan1(db.Model):
    __tablename__ = 'CoursePlan1'
    id = db.Column(db.Integer, primary_key=True)
    stage = db.Column(db.String(50))
    semester = db.Column(db.String(50))
    subject_ar = db.Column(db.String(255))
    subject_en = db.Column(db.String(255))
    theoretical_hrs = db.Column(db.Integer)
    practical_hrs = db.Column(db.Integer)
    total_units = db.Column(db.Integer)
    instructor_name = db.Column(db.String(255))

class CustomTable(db.Model):
    __tablename__ = 'CustomTables'
    Table_ID = db.Column(db.Integer, primary_key=True, autoincrement=True)
    Table_Name = db.Column(db.String(100), unique=True)
    Table_Data = db.Column(db.Text)
    Created_At = db.Column(db.DateTime, default=datetime.now)
    Updated_At = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class TableBackup(db.Model):
    __tablename__ = 'TableBackups'
    Backup_ID = db.Column(db.Integer, primary_key=True, autoincrement=True)
    Original_Table = db.Column(db.String(100))
    Backup_Table = db.Column(db.String(100), unique=True)
    Created_At = db.Column(db.DateTime, default=datetime.now)
    Table_Data = db.Column(db.Text)
    Backup_Reason = db.Column(db.String(200))
    Display_Name = db.Column(db.String(200), nullable=True)  # الاسم الظاهر للمستخدم

class SmartSchedule(db.Model):
    __tablename__ = 'SmartSchedule'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    stage = db.Column(db.Integer, nullable=False)
    section = db.Column(db.String(10), nullable=False)
    day = db.Column(db.String(20), nullable=False)
    time_slot = db.Column(db.String(30), nullable=False)
    subject_id = db.Column(db.Integer, nullable=True)
    subject_name = db.Column(db.String(200), nullable=False)
    teacher = db.Column(db.String(100), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class LabSelectedComputers(db.Model):
    __tablename__ = 'LabSelectedComputers'
    ID = db.Column(db.Integer, primary_key=True, autoincrement=True)
    Lab_ID = db.Column(db.Integer, db.ForeignKey('comLab.Lab_ID', ondelete='CASCADE'))
    PC_Number = db.Column(db.Integer)

# ------------------------------- دوال مساعدة -------------------------------
def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('admin_logged_in'):
            return jsonify({'error': 'غير مصرح'}), 401
        return f(*args, **kwargs)
    return decorated_function

def is_connected():
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=2)
        return True
    except:
        return False

def get_db_connection():
    try:
        conn = pyodbc.connect(connection_string, timeout=30)
        return conn
    except pyodbc.Error as e:
        print(f"خطأ في الاتصال بقاعدة البيانات: {e}")
        return None
    except Exception as e:
        print(f"خطأ غير متوقع: {e}")
        return None

def get_lab_enrichment(software_str):
    if not software_str or software_str is None:
        return "تخصص تقني عام", "فحص دوري"
    s = str(software_str).lower()
    if 'sql' in s or 'قواعد' in s:
        return "نظم قواعد البيانات", "تحديث SQL Server 2022"
    if 'c++' in s or 'فيجول' in s or 'ستوديو' in s:
        return "هندسة البرمجيات", "نصب Visual Studio SDK"
    if 'شبكات' in s or 'net' in s or 'باكيت' in s:
        return "شبكات الحاسوب", "تحديث Cisco Packet Tracer"
    if 'iot' in s or 'إنترنت' in s:
        return "الأنظمة الذكية", "تحديث Arduino IDE"
    if 'office' in s or 'أوفيس' in s:
        return "تطبيقات مكتبية", "تحديث Microsoft Office"
    return "تكنولوجيا المعلومات", "تحديثات دورية"

def create_table_backup(original_table_name):
    if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', original_table_name):
        return None
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?", (original_table_name,))
        if cursor.fetchone()[0] == 0:
            return None
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_table_name = f"{original_table_name}_backup_{timestamp}"
        cursor.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?", (backup_table_name,))
        if cursor.fetchone()[0] > 0:
            backup_table_name = f"{original_table_name}_backup_{timestamp}_{secrets.token_hex(4)}"
        cursor.execute(f"SELECT * INTO {backup_table_name} FROM {original_table_name}")
        cursor.execute("""
            INSERT INTO TableBackups (Original_Table, Backup_Table, Created_At)
            VALUES (?, ?, ?)
        """, (original_table_name, backup_table_name, datetime.now()))
        conn.commit()
        return {'backup_name': backup_table_name, 'original_table': original_table_name, 'created_at': datetime.now().isoformat()}
    except Exception as e:
        print(f"خطأ في إنشاء النسخة الاحتياطية: {e}")
        conn.rollback()
        return None
    finally:
        cursor.close()
        conn.close()

def create_schedule_backup(stage, backup_name=None):
    if not backup_name:
        backup_name = f"SmartSchedule_backup_{stage}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    backup_name = re.sub(r'[^\w\u0600-\u06FF\s-]', '_', backup_name)
    conn = get_db_connection()
    if not conn:
        return None
    cursor = conn.cursor()
    try:
        temp_table = f"{backup_name}_temp"
        cursor.execute(f"SELECT * INTO {temp_table} FROM SmartSchedule WHERE stage = ?", (stage,))
        cursor.execute(f"SELECT * INTO {backup_name} FROM {temp_table}")
        cursor.execute(f"DROP TABLE {temp_table}")
        cursor.execute("""
            INSERT INTO TableBackups (Original_Table, Backup_Table, Created_At, Backup_Reason)
            VALUES (?, ?, ?, ?)
        """, ('SmartSchedule', backup_name, datetime.now(), f'نسخة للمرحلة {stage}'))
        conn.commit()
        return {'backup_name': backup_name, 'stage': stage, 'created_at': datetime.now().isoformat()}
    except Exception as e:
        print(f"خطأ في إنشاء نسخة الجدول الذكي: {e}")
        conn.rollback()
        return None
    finally:
        cursor.close()
        conn.close()

# ------------------------------- نظام مصادقة المسؤول (كلمة مرور ثابتة) -------------------------------
ADMIN_PW_FILE = Path(APP_DATA_DIR) / ".admin_pw_hash"
ADMIN_ENV_VAR = "admin123"
DEFAULT_ADMIN_PASSWORD = "admin123"

def hash_password(pw: str) -> str:
    return generate_password_hash(pw)

def verify_password(pw: str, hashed: str) -> bool:
    return check_password_hash(hashed, pw)

def setup_admin_password():
    if not ADMIN_PW_FILE.exists():
        default_hash = hash_password(DEFAULT_ADMIN_PASSWORD)
        ADMIN_PW_FILE.write_text(default_hash)

def authenticate_admin(password: str) -> bool:
    if not ADMIN_PW_FILE.exists():
        setup_admin_password()
    stored_hash = ADMIN_PW_FILE.read_text().strip()
    return verify_password(password, stored_hash)

setup_admin_password()

# ------------------------------- إعداد الذكاء الاصطناعي Gemini -------------------------------
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', "AIzaSyDSze1Tbew-9eJ4JVTW6Uzeg7ZkjPT5Deg")
if GEMINI_API_KEY and GEMINI_API_KEY != "AIzaSyDSze1Tbew-9eJ4JVTW6Uzeg7ZkjPT5Deg":
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(model_name="models/gemini-pro")
else:
    model = None
    print("⚠️ لم يتم تكوين Gemini API بشكل آمن. يرجى تعيين GEMINI_API_KEY في البيئة.")

# ------------------------------- المسارات (Routes) -------------------------------
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/dashboard')
def dashboard():
    try:
        labs = Lab.query.order_by(Lab.Lab_ID).all()
        lab_data = []
        for lab in labs:
            lab_dict = {
                'Lab_ID': lab.Lab_ID, 'Lab_Name': lab.Lab_Name, 'Supervisor': lab.Supervisor,
                'Computer_Count': lab.Computer_Count, 'Number_of_seats': lab.Number_of_seats,
                'Basic_Software': lab.Basic_Software, 'computer_error': lab.computer_error or 'لا يوجد',
                'Lab_Description': lab.Lab_Description or 'لا يوجد وصف', 'lab_code': lab.lab_code
            }
            specialty, update = get_lab_enrichment(lab.Basic_Software)
            lab_dict['ai_specialty'] = specialty
            lab_dict['ai_update'] = update
            lab_data.append(lab_dict)
        subjects = []
        try:
            conn = pyodbc.connect(connection_string)
            cursor = conn.cursor()
            cursor.execute("SELECT Subject_ID, Subject_Name, Stage, Course, Teacher_Name FROM Subjects ORDER BY Stage, Course")
            subjects = cursor.fetchall()
            conn.close()
        except Exception as e:
            print(f"⚠️ خطأ في جلب المواد: {e}")
        return render_template('Smart_laboratory_management.html', labs=lab_data, subjects=subjects, is_admin=session.get('is_admin', False))
    except Exception as e:
        return f"<h1>خطأ في قاعدة البيانات</h1><p>{str(e)}</p><a href='/'>العودة للرئيسية</a>"

@app.route('/smart_schedule')
def smart_schedule_page():
    return render_template('smart_schedule.html')

@app.route('/export_schedule')
def export_schedule():
    try:
        schedules = SmartSchedule.query.order_by(SmartSchedule.stage, SmartSchedule.section, SmartSchedule.day, SmartSchedule.time_slot).all()
        days = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
        time_slots = ['08:00-10:00', '10:00-12:00', '12:00-14:00', '14:00-16:00']
        stage1_count = Subject.query.filter_by(Stage=1).count()
        stage2_count = Subject.query.filter_by(Stage=2).count()
        export_date = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        schedule_data = {1: {'A': {}, 'B': {}}, 2: {'A': {}, 'B': {}}}
        for s in schedules:
            if s.stage in schedule_data:
                schedule_data[s.stage][s.section].setdefault(s.day, {})[s.time_slot] = {
                    'subject_name': s.subject_name,
                    'teacher': s.teacher
                }
        return render_template('export_schedule.html', 
                               export_date=export_date,
                               stage1_count=stage1_count,
                               stage2_count=stage2_count,
                               days=days,
                               time_slots=time_slots,
                               schedule_data=schedule_data)
    except Exception as e:
        return f"<h1>خطأ في تصدير الجدول</h1><p>{str(e)}</p>"

@app.route('/offline')
def offline_page():
    return render_template('offline.html')

# ------------------------------- مسارات الجدول الذكي (API) -------------------------------
@app.route('/api/schedule', methods=['GET'])
def get_schedule():
    stage = request.args.get('stage', 'all')
    try:
        if stage == 'all':
            schedules = SmartSchedule.query.all()
        else:
            schedules = SmartSchedule.query.filter_by(stage=int(stage)).all()
        schedule_data = {1: {'A': {}, 'B': {}}, 2: {'A': {}, 'B': {}}}
        days = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
        time_slots = ['08:00-10:00', '10:00-12:00', '12:00-14:00', '14:00-16:00']
        for s in schedules:
            if s.stage in schedule_data and s.day in days and s.time_slot in time_slots:
                schedule_data[s.stage][s.section].setdefault(s.day, {})[s.time_slot] = {
                    'subject_id': s.subject_id,
                    'subject_name': s.subject_name,
                    'teacher': s.teacher
                }
        return jsonify({'success': True, 'data': schedule_data})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/schedule/save', methods=['POST'])
@admin_required
def save_schedule_entry():
    data = request.json
    stage = data.get('stage')
    section = data.get('section')
    day = data.get('day')
    time_slot = data.get('time')
    subject_id = data.get('subject_id')
    subject_name = data.get('subject_name')
    teacher = data.get('teacher')
    if not all([stage, section, day, time_slot, subject_name, teacher]):
        return jsonify({'error': 'بيانات غير مكتملة'}), 400
    try:
        existing = SmartSchedule.query.filter_by(stage=stage, section=section, day=day, time_slot=time_slot).first()
        if existing:
            existing.subject_id = subject_id
            existing.subject_name = subject_name
            existing.teacher = teacher
            existing.updated_at = datetime.now()
        else:
            new_entry = SmartSchedule(
                stage=stage, section=section, day=day, time_slot=time_slot,
                subject_id=subject_id, subject_name=subject_name, teacher=teacher
            )
            db.session.add(new_entry)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/schedule/delete', methods=['DELETE'])
@admin_required
def delete_schedule_entry():
    data = request.json
    stage = data.get('stage')
    section = data.get('section')
    day = data.get('day')
    time_slot = data.get('time')
    try:
        entry = SmartSchedule.query.filter_by(stage=stage, section=section, day=day, time_slot=time_slot).first()
        if entry:
            db.session.delete(entry)
            db.session.commit()
            return jsonify({'success': True})
        return jsonify({'success': False, 'error': 'غير موجود'}), 404
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/schedule/clear-section', methods=['POST'])
@admin_required
def clear_section_schedule():
    data = request.json
    stage = data.get('stage')
    section = data.get('section')
    if not stage or not section:
        return jsonify({'error': 'المرحلة والشعبة مطلوبة'}), 400
    try:
        deleted = SmartSchedule.query.filter_by(stage=stage, section=section).delete()
        db.session.commit()
        return jsonify({'success': True, 'deleted_count': deleted})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/schedule/save-all', methods=['POST'])
@admin_required
def save_all_schedule():
    data = request.json
    stage = data.get('stage')
    schedule_data = data.get('data', {})
    if stage is None:
        return jsonify({'error': 'المرحلة مطلوبة'}), 400
    try:
        if stage == 'all':
            for st in [1, 2]:
                SmartSchedule.query.filter_by(stage=st).delete()
                for section in ['A', 'B']:
                    if str(st) in schedule_data and section in schedule_data[str(st)]:
                        for day, times in schedule_data[str(st)][section].items():
                            if times and isinstance(times, dict):
                                for time_slot, subject in times.items():
                                    if subject and subject.get('subject_name'):
                                        new_entry = SmartSchedule(
                                            stage=st, section=section, day=day, time_slot=time_slot,
                                            subject_id=subject.get('subject_id'),
                                            subject_name=subject.get('subject_name'),
                                            teacher=subject.get('teacher', 'غير محدد')
                                        )
                                        db.session.add(new_entry)
        else:
            stage_int = int(stage)
            SmartSchedule.query.filter_by(stage=stage_int).delete()
            for section in ['A', 'B']:
                if section in schedule_data and schedule_data[section]:
                    for day, times in schedule_data[section].items():
                        if times and isinstance(times, dict):
                            for time_slot, subject in times.items():
                                if subject and subject.get('subject_name'):
                                    new_entry = SmartSchedule(
                                        stage=stage_int, section=section, day=day, time_slot=time_slot,
                                        subject_id=subject.get('subject_id'),
                                        subject_name=subject.get('subject_name'),
                                        teacher=subject.get('teacher', 'غير محدد')
                                    )
                                    db.session.add(new_entry)
        db.session.commit()
        return jsonify({'success': True, 'message': 'تم حفظ الجدول بنجاح'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
@app.route('/api/schedule/generate', methods=['POST'])
@admin_required
def generate_schedule():
    # ... (جلب المواد)
    subjects_list = subjects  # قائمة المواد
    offset = max(1, len(subjects_list) // 2)  # إزاحة تعتمد على عدد المواد

    for section in ['A', 'B']:
        # اختيار القائمة الأساسية للمواد
        if section == 'A':
            ordered_subjects = subjects_list
        else:
            # إزاحة القائمة للشعبة B
            ordered_subjects = subjects_list[offset:] + subjects_list[:offset]

        # توزيع المواد الموسعة على الخلايا
        for idx, subject in enumerate(itertools.cycle(ordered_subjects)):
            if idx >= total_cells:
                break
            day = days[idx % len(days)]
            time_slot = time_slots[(idx // len(days)) % len(time_slots)]
            # ... حفظ المدخل

@app.route('/api/schedule/resolve-conflicts', methods=['POST'])
@admin_required
def resolve_conflicts_endpoint():
    data = request.json
    stage = data.get('stage')
    if not stage:
        return jsonify({'error': 'المرحلة مطلوبة'}), 400
    
    try:
        # جلب جميع حصص المرحلة
        entries = SmartSchedule.query.filter_by(stage=stage).all()
        if not entries:
            return jsonify({'success': False, 'error': 'لا توجد حصص لهذه المرحلة'}), 400
        
        # تجميع الحصص حسب الشعبة
        sections = {'A': [], 'B': []}
        for e in entries:
            sections[e.section].append(e)
        
        # كشف التضارب: مدرس واحد في نفس اليوم والوقت بين الشعبتين
        conflicts = []
        teacher_time_map = {}
        for e in entries:
            key = (e.teacher, e.day, e.time_slot)
            if key in teacher_time_map:
                conflicts.append({
                    'teacher': e.teacher,
                    'day': e.day,
                    'time': e.time_slot,
                    'section1': teacher_time_map[key],
                    'section2': e.section,
                    'subject1': teacher_time_map[key].subject_name,
                    'subject2': e.subject_name
                })
            else:
                teacher_time_map[key] = e
        
        if not conflicts:
            return jsonify({'success': True, 'message': 'لا توجد تضاربات في الجدول الحالي', 'fixed': 0})
        
        # محاولة حل التضارب: تبديل إحدى الحصتين بوقت آخر غير مضارب
        fixed_count = 0
        days = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
        time_slots = ['08:00-10:00', '10:00-12:00', '12:00-14:00', '14:00-16:00']
        
        for conflict in conflicts:
            # نأخذ الحصة الثانية (أي حصة) ونحاول نقلها
            entry_to_move = None
            for e in entries:
                if e.teacher == conflict['teacher'] and e.day == conflict['day'] and e.time_slot == conflict['time'] and e.section == conflict['section2']:
                    entry_to_move = e
                    break
            if not entry_to_move:
                continue
            
            # البحث عن وقت بديل
            moved = False
            for day in days:
                for time_slot in time_slots:
                    if day == conflict['day'] and time_slot == conflict['time']:
                        continue
                    # التحقق من عدم التضارب مع نفس المدرس في الشعبتين
                    conflict_with_other = any(
                        e.teacher == entry_to_move.teacher and e.day == day and e.time_slot == time_slot
                        for e in entries if e.section != entry_to_move.section
                    )
                    conflict_with_same = any(
                        e.day == day and e.time_slot == time_slot
                        for e in entries if e.section == entry_to_move.section
                    )
                    if not conflict_with_other and not conflict_with_same:
                        entry_to_move.day = day
                        entry_to_move.time_slot = time_slot
                        entry_to_move.updated_at = datetime.now()
                        moved = True
                        fixed_count += 1
                        break
                if moved:
                    break
        
        db.session.commit()
        return jsonify({
            'success': True,
            'message': f'تم حل {fixed_count} تضارب من أصل {len(conflicts)}',
            'fixed': fixed_count,
            'remaining': len(conflicts) - fixed_count
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
@app.route('/api/schedule/check-conflict', methods=['POST'])
def check_schedule_conflict():
    data = request.json
    stage = data.get('stage')
    section = data.get('section')
    day = data.get('day')
    time_slot = data.get('time')
    teacher = data.get('teacher')
    subject_id = data.get('subject_id')
    try:
        # تضارب في نفس الشعبة
        conflict_same = SmartSchedule.query.filter(
            SmartSchedule.stage == stage,
            SmartSchedule.section == section,
            SmartSchedule.day == day,
            SmartSchedule.time_slot == time_slot
        ).first()
        if conflict_same:
            return jsonify({'hasConflict': True, 'message': f'يوجد مادة "{conflict_same.subject_name}" في نفس الوقت للشعبة {section}'})
        
        # تضارب مع نفس المدرس في الشعبة الأخرى (نفس المرحلة)
        if teacher:
            conflict_teacher_other = SmartSchedule.query.filter(
                SmartSchedule.stage == stage,
                SmartSchedule.teacher == teacher,
                SmartSchedule.day == day,
                SmartSchedule.time_slot == time_slot,
                SmartSchedule.section != section
            ).first()
            if conflict_teacher_other:
                return jsonify({'hasConflict': True, 'message': f'المدرس {teacher} يدرس مادة "{conflict_teacher_other.subject_name}" للشعبة {conflict_teacher_other.section} في نفس الوقت'})
        
        return jsonify({'hasConflict': False})
    except Exception as e:
        return jsonify({'hasConflict': False, 'error': str(e)}), 500
# ------------------------------- مسارات المواد الدراسية -------------------------------
@app.route('/api/subjects', methods=['GET'])
def get_subjects_api():
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'error': 'فشل الاتصال'}), 500
        cursor = conn.cursor()
        cursor.execute("SELECT Subject_ID, Subject_Name, Stage, Course, Theory_Hours, Practical_Hours, Teacher_Name FROM Subjects ORDER BY Stage, Course")
        rows = cursor.fetchall()
        subjects = [{'id': r[0], 'name': r[1], 'stage': r[2], 'course': r[3],
                    'theoretical': r[4], 'practical': r[5], 'teacher': r[6]} for r in rows]
        conn.close()
        return jsonify({'success': True, 'data': subjects})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/subjects/<int:subject_id>', methods=['GET'])
@admin_required
def get_subject(subject_id):
    try:
        subject = Subject.query.get(subject_id)
        if not subject:
            return jsonify({'error': 'غير موجود'}), 404
        return jsonify({
            'success': True,
            'data': {
                'id': subject.Subject_ID,
                'name': subject.Subject_Name,
                'stage': subject.Stage,
                'course': subject.Course,
                'theoretical': subject.Theory_Hours,
                'practical': subject.Practical_Hours,
                'teacher': subject.Teacher_Name
            }
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/subjects/<int:subject_id>', methods=['PUT'])
@admin_required
def update_subject(subject_id):
    data = request.json
    subject = Subject.query.get(subject_id)
    if not subject:
        return jsonify({'error': 'غير موجود'}), 404
    try:
        subject.Subject_Name = data.get('name_ar', subject.Subject_Name)
        subject.Teacher_Name = data.get('teacher', subject.Teacher_Name)
        subject.Stage = int(data.get('stage', subject.Stage))
        subject.Course = int(data.get('course', subject.Course))
        subject.Theory_Hours = int(data.get('theoretical', subject.Theory_Hours))
        subject.Practical_Hours = int(data.get('practical', subject.Practical_Hours))
        subject.Practical_Teacher = data.get('teacher', subject.Practical_Teacher)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/subjects/<int:subject_id>', methods=['DELETE'])
@admin_required
def delete_subject(subject_id):
    try:
        SmartSchedule.query.filter_by(subject_id=subject_id).delete()
        subject = Subject.query.get(subject_id)
        if not subject:
            return jsonify({'error': 'غير موجود'}), 404
        db.session.delete(subject)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.route('/api/subjects/check-usage/<int:subject_id>', methods=['GET'])
def check_subject_usage(subject_id):
    try:
        used = SmartSchedule.query.filter_by(subject_id=subject_id).first() is not None
        return jsonify({'used': used})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/subjects/add', methods=['POST'])
@admin_required
def add_subject():
    data = request.json
    name_ar = data.get('name_ar')
    name_en = data.get('name_en', '')
    teacher = data.get('teacher')
    stage = data.get('stage')
    course = data.get('course', 1)
    theoretical = data.get('theoretical', 0)
    practical = data.get('practical', 0)
    if not name_ar or not teacher or not stage:
        return jsonify({'error': 'بيانات غير مكتملة'}), 400
    try:
        exists = Subject.query.filter_by(Subject_Name=name_ar, Stage=stage, Course=course).first()
        if exists:
            return jsonify({'error': 'المادة موجودة بالفعل'}), 400
        new_subject = Subject(
            Subject_Name=name_ar, Stage=stage, Course=course,
            Theory_Hours=theoretical, Practical_Hours=practical,
            Teacher_Name=teacher, Practical_Teacher=teacher
        )
        db.session.add(new_subject)
        db.session.commit()
        return jsonify({'success': True, 'subject_id': new_subject.Subject_ID})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

# ------------------------------- مسارات النسخ الاحتياطي -------------------------------
@app.route('/api/backups', methods=['GET'])
@admin_required
def get_backups():
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT Backup_ID, Original_Table, Backup_Table, Created_At FROM TableBackups ORDER BY Created_At DESC")
        rows = cursor.fetchall()
        backups = [{'backup_id': r[0], 'original_table': r[1], 'backup_table': r[2],
                   'created_at': r[3].isoformat() if r[3] else None} for r in rows]
        return jsonify({'success': True, 'backups': backups})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/backups/count', methods=['GET'])
@admin_required
def get_backups_count():
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM TableBackups")
        count = cursor.fetchone()[0] or 0
        return jsonify({'success': True, 'count': count})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/backups/create', methods=['POST'])
@admin_required
def create_backup_api():
    data = request.json
    stage = data.get('stage')
    backup_name = data.get('backup_name', '').strip()
    display_name = backup_name  # حفظ الاسم الأصلي قبل التطهير
    
    # إنشاء اسم تقني آمن للجدول
    safe_name = re.sub(r'[^A-Za-z0-9_]', '_', backup_name) if backup_name else ''
    if not safe_name or len(safe_name) < 3:
        safe_name = None  # سيتم إنشاء اسم تلقائي لاحقاً
    
    if stage == 'all':
        result = create_table_backup('SmartSchedule', safe_name, display_name)
        # ...
@app.route('/api/backups/restore/<backup_name>', methods=['POST'])
@admin_required
def restore_backup_api(backup_name):
    backup_name = re.sub(r'[^A-Za-z0-9_]', '_', backup_name)
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT Original_Table FROM TableBackups WHERE Backup_Table = ?", (backup_name,))
        row = cursor.fetchone()
        if not row:
            return jsonify({'error': 'النسخة غير موجودة'}), 404
        original_table = row[0]
        cursor.execute(f"DROP TABLE IF EXISTS {original_table}")
        cursor.execute(f"SELECT * INTO {original_table} FROM [{backup_name}]")
        conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/backups/delete/<backup_name>', methods=['DELETE'])
@admin_required
def delete_backup_api(backup_name):
    backup_name = re.sub(r'[^A-Za-z0-9_]', '_', backup_name)
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        cursor.execute(f"DROP TABLE IF EXISTS [{backup_name}]")
        cursor.execute("DELETE FROM TableBackups WHERE Backup_Table = ?", (backup_name,))
        conn.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/view-backup/<backup_name>', methods=['GET'])
@admin_required
def view_backup(backup_name):
    backup_name = re.sub(r'[^A-Za-z0-9_]', '_', backup_name)
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        cursor.execute(f"SELECT * FROM [{backup_name}]")
        rows = cursor.fetchall()
        columns = [column[0] for column in cursor.description]
        result = [{columns[i]: row[i] for i in range(len(columns))} for row in rows]
        return jsonify({'success': True, 'data': result})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

# ------------------------------- مسارات الخطط الدراسية -------------------------------
@app.route('/api/check-plan-exists', methods=['GET'])
def check_plan_exists():
    stage = request.args.get('stage')
    semester = request.args.get('semester')
    if not stage or not semester:
        return jsonify({'error': 'المرحلة والفصل مطلوبان'}), 400
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM CoursePlan1 WHERE stage = ? AND semester = ?", (stage, semester))
        count = cursor.fetchone()[0]
        return jsonify({'exists': count > 0})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/add-plan', methods=['POST'])
@admin_required
def add_plan():
    data = request.json
    stage = data.get('stage')
    semester = data.get('semester')
    table_data = data.get('data', [])
    if not stage or not semester:
        return jsonify({'error': 'المرحلة والفصل مطلوبان'}), 400
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT MAX(id) FROM CoursePlan1")
        max_id = cursor.fetchone()[0] or 0
        for i, row in enumerate(table_data):
            new_id = max_id + i + 1
            cursor.execute("""
                INSERT INTO CoursePlan1 (id, stage, semester, subject_ar, subject_en, theoretical_hrs, practical_hrs, total_units, instructor_name)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (new_id, stage, semester, row.get('subject_ar', ''), row.get('subject_en', ''),
                  row.get('theoretical_hrs', 0), row.get('practical_hrs', 0),
                  row.get('total_units', 0), row.get('instructor_name', '')))
        conn.commit()
        return jsonify({'success': True, 'message': f'تم إضافة {len(table_data)} سجل بنجاح'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/update-plan', methods=['PUT'])
@admin_required
def update_plan():
    data = request.json
    stage = data.get('stage')
    semester = data.get('semester')
    table_data = data.get('data', [])
    create_backup = data.get('create_backup', True)
    if not stage or not semester:
        return jsonify({'error': 'المرحلة والفصل مطلوبان'}), 400
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال'}), 500
    cursor = conn.cursor()
    try:
        backup_info = None
        if create_backup:
            backup_info = create_table_backup('CoursePlan1')
        cursor.execute("DELETE FROM CoursePlan1 WHERE stage = ? AND semester = ?", (stage, semester))
        cursor.execute("SELECT MAX(id) FROM CoursePlan1")
        max_id = cursor.fetchone()[0] or 0
        for i, row in enumerate(table_data):
            new_id = max_id + i + 1
            cursor.execute("""
                INSERT INTO CoursePlan1 (id, stage, semester, subject_ar, subject_en, theoretical_hrs, practical_hrs, total_units, instructor_name)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (new_id, stage, semester, row.get('subject_ar', ''), row.get('subject_en', ''),
                  row.get('theoretical_hrs', 0), row.get('practical_hrs', 0),
                  row.get('total_units', 0), row.get('instructor_name', '')))
        conn.commit()
        response = {'success': True, 'message': f'تم تحديث {len(table_data)} سجل بنجاح', 'backup_created': backup_info is not None}
        if backup_info:
            response['backup_name'] = backup_info['backup_name']
        return jsonify(response)
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

# ------------------------------- مسارات API إضافية -------------------------------
@app.route('/api/search', methods=['GET'])
def search_all():
    query = request.args.get('q', '').strip()
    search_type = request.args.get('type', 'all')
    if not query:
        return jsonify({'success': True, 'results': []})
    results = {'labs': [], 'subjects': [], 'plans': []}
    try:
        if search_type in ['all', 'labs']:
            labs = Lab.query.filter(
                (Lab.Lab_Name.contains(query)) | 
                (Lab.Supervisor.contains(query)) | 
                (Lab.Basic_Software.contains(query))
            ).all()
            for lab in labs:
                results['labs'].append({
                    'id': lab.Lab_ID, 'name': lab.Lab_Name,
                    'supervisor': lab.Supervisor, 'computers': lab.Computer_Count,
                    'type': 'lab'
                })
        if search_type in ['all', 'subjects']:
            conn = get_db_connection()
            if conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT Subject_ID, Subject_Name, Stage, Teacher_Name 
                    FROM Subjects 
                    WHERE Subject_Name LIKE ? OR Teacher_Name LIKE ?
                """, (f'%{query}%', f'%{query}%'))
                rows = cursor.fetchall()
                for row in rows:
                    results['subjects'].append({
                        'id': row[0], 'name': row[1],
                        'stage': row[2], 'teacher': row[3],
                        'type': 'subject'
                    })
                conn.close()
        if search_type in ['all', 'plans']:
            conn = get_db_connection()
            if conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT id, stage, semester, subject_ar, instructor_name 
                    FROM CoursePlan1
                    WHERE subject_ar LIKE ? OR subject_en LIKE ? OR instructor_name LIKE ?
                """, (f'%{query}%', f'%{query}%', f'%{query}%'))
                rows = cursor.fetchall()
                for row in rows:
                    results['plans'].append({
                        'id': row[0], 'stage': row[1], 'semester': row[2],
                        'subject': row[3], 'instructor': row[4],
                        'type': 'plan'
                    })
                conn.close()
        return jsonify({'success': True, 'results': results})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/labs', methods=['GET'])
def get_labs_api():
    try:
        labs = Lab.query.all()
        lab_list = [{'id': l.Lab_ID, 'name': l.Lab_Name, 'supervisor': l.Supervisor, 
                    'computers': l.Computer_Count, 'seats': l.Number_of_seats} for l in labs]
        return jsonify({'success': True, 'data': lab_list})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/plans', methods=['GET'])
def get_plans():
    stage = request.args.get('stage', 'all')
    semester = request.args.get('semester', 'all')
    conn = get_db_connection()
    if not conn:
        return jsonify({'error': 'فشل الاتصال بقاعدة البيانات'}), 500
    cursor = conn.cursor()
    query = "SELECT id, stage, semester, subject_ar, subject_en, theoretical_hrs, practical_hrs, total_units, instructor_name FROM CoursePlan1 WHERE 1=1"
    params = []
    if stage != 'all':
        query += " AND stage = ?"
        params.append(stage)
    if semester != 'all':
        query += " AND semester = ?"
        params.append(semester)
    query += " ORDER BY stage, semester, id"
    try:
        cursor.execute(query, params)
        rows = cursor.fetchall()
        columns = [column[0] for column in cursor.description]
        result = [{columns[i]: row[i] for i in range(len(columns))} for row in rows]
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        cursor.close()
        conn.close()

@app.route('/api/teachers', methods=['GET'])
def get_teachers():
    try:
        conn = get_db_connection()
        if not conn:
            return jsonify({'success': False, 'error': 'فشل الاتصال'}), 500
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT Teacher_Name, 'نظري' as Type FROM Subjects WHERE Teacher_Name IS NOT NULL AND Teacher_Name != ''
            UNION
            SELECT DISTINCT Practical_Teacher, 'عملي' as Type FROM Subjects WHERE Practical_Teacher IS NOT NULL AND Practical_Teacher != ''
            UNION
            SELECT DISTINCT Instructor, 'عام' as Type FROM ComputerDept_Curriculum WHERE Instructor IS NOT NULL AND Instructor != ''
            ORDER BY Teacher_Name
        """)
        rows = cursor.fetchall()
        teachers = []
        seen = set()
        for row in rows:
            name = row[0] if row[0] else ''
            if name and name not in seen:
                seen.add(name)
                teachers.append({'name': name, 'type': row[1] or 'عام'})
        conn.close()
        return jsonify({'success': True, 'data': teachers})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/ask_ai', methods=['POST'])
def ask_ai():
    try:
        user_query = request.json.get('prompt')
        if not user_query:
            return jsonify({"reply": "الرجاء كتابة سؤال."})
        if len(user_query) > 500:
            return jsonify({"reply": "السؤال طويل جداً. يرجى الاختصار (حد أقصى 500 حرف)."})
        labs = Lab.query.all()
        if labs:
            knowledge_base = "بيانات المختبرات:\n" + "\n".join(
                [f"- مختبر {l.Lab_Name}: المشرف {l.Supervisor}, عدد الحواسيب {l.Computer_Count}, البرامج: {l.Basic_Software}" for l in labs]
            )
        else:
            knowledge_base = "لا توجد مختبرات مسجلة حالياً."
        full_prompt = f"""أنت مساعد ذكي لقسم تقنيات الحاسوب في الكلية التقنية الوسطى.
البيانات المتوفرة:
{knowledge_base}
سؤال المستخدم: {user_query}
يرجى الإجابة باللغة العربية الفصحى، بشكل مختصر ومفيد."""
        if is_connected() and model:
            try:
                response = model.generate_content(full_prompt)
                return jsonify({"reply": response.text})
            except Exception as e:
                print(f"⚠️ فشل Gemini: {e}")
                return jsonify({"reply": "عذراً، حدث خطأ في الاتصال بالمساعد الذكي."})
        return jsonify({"reply": "عذراً، لا يوجد اتصال بالإنترنت حالياً أو أن مفتاح API غير صحيح."})
    except Exception as e:
        return jsonify({"reply": f"خطأ في النظام: {str(e)}"})

# ------------------------------- إدارة المختبرات (إضافة، تحديث، حذف) -------------------------------
@app.route('/add_lab', methods=['POST'])
@admin_required
def add_lab():
    try:
        lab_name = request.form.get('lab_name')
        supervisor = request.form.get('supervisor')
        computer_count = request.form.get('count')
        seats = request.form.get('seats')
        lab_password = request.form.get('lab_password')
        if not lab_name or not supervisor or not computer_count or not seats:
            return "<script>alert('❌ جميع الحقول المطلوبة يجب أن تمتلئ'); window.history.back();</script>"
        lab_code = None
        if lab_password and lab_password.strip().isdigit():
            lab_code = int(lab_password.strip())
        elif lab_password and not lab_password.strip().isdigit():
            return "<script>alert('❌ كلمة السر يجب أن تكون أرقاماً فقط'); window.history.back();</script>"
        if lab_code is not None:
            existing = Lab.query.filter_by(lab_code=lab_code).first()
            if existing:
                return "<script>alert('❌ رمز المختبر مستخدم بالفعل'); window.history.back();</script>"
        new_lab = Lab(
            Lab_Name=lab_name, Supervisor=supervisor, Computer_Count=int(computer_count),
            Number_of_seats=int(seats), Basic_Software=request.form.get('software', ''),
            computer_error=request.form.get('error', ''), Lab_Description=request.form.get('description', ''),
            lab_code=lab_code
        )
        db.session.add(new_lab)
        db.session.commit()
        return "<script>alert('✅ تم إضافة المختبر بنجاح'); window.location.href = '/dashboard';</script>"
    except Exception as e:
        return f"<script>alert('❌ خطأ: {str(e)}'); window.history.back();</script>"

@app.route('/update/<int:Lab_ID>', methods=['POST'])
@admin_required
def update_lab(Lab_ID):
    lab = Lab.query.get_or_404(Lab_ID)
    user_provided_code = request.form.get('lab_password')
    if lab.lab_code is not None:
        try:
            lab_code_int = int(lab.lab_code)
            user_code_int = int(user_provided_code) if user_provided_code and user_provided_code.strip().isdigit() else None
            if user_code_int is None or lab_code_int != user_code_int:
                return "<script>alert('❌ رمز التحقق غير صحيح! لا يمكن تعديل المختبر.'); window.history.back();</script>"
        except ValueError:
            return "<script>alert('❌ رمز التحقق يجب أن يكون رقماً'); window.history.back();</script>"
    try:
        lab.Lab_Name = request.form.get('lab_name')
        lab.Supervisor = request.form.get('supervisor')
        lab.Computer_Count = int(request.form.get('count'))
        lab.Number_of_seats = int(request.form.get('seats'))
        lab.Basic_Software = request.form.get('software', '')
        lab.computer_error = request.form.get('error', '')
        lab.Lab_Description = request.form.get('description', '')
        db.session.commit()
        return "<script>alert('✅ تم تحديث البيانات بنجاح'); window.location.href = '/dashboard';</script>"
    except Exception as e:
        return f"<script>alert('❌ خطأ: {str(e)}'); window.history.back();</script>"

@app.route('/delete/<int:Lab_ID>', methods=['POST'])
@admin_required
def delete_lab(Lab_ID):
    lab = Lab.query.get_or_404(Lab_ID)
    user_provided_code = request.form.get('lab_code_delete')
    if lab.lab_code is not None:
        try:
            lab_code_int = int(lab.lab_code)
            user_code_int = int(user_provided_code) if user_provided_code and user_provided_code.strip().isdigit() else None
            if user_code_int is None or lab_code_int != user_code_int:
                return "<script>alert('❌ رمز التحقق خاطئ! لا يمكن حذف المختبر.'); window.history.back();</script>"
        except ValueError:
            return "<script>alert('❌ رمز التحقق يجب أن يكون رقماً'); window.history.back();</script>"
    try:
        lab_name = lab.Lab_Name
        db.session.delete(lab)
        db.session.commit()
        return f"<script>alert('✅ تم حذف المختبر \"{lab_name}\" بنجاح'); window.location.href = '/dashboard';</script>"
    except Exception as e:
        return f"<script>alert('❌ خطأ: {str(e)}'); window.history.back();</script>"

# ------------------------------- مسارات إدارة الحاسبات المختارة -------------------------------
@app.route('/api/lab/<int:lab_id>/selected-computers', methods=['GET'])
def get_selected_computers(lab_id):
    try:
        comps = LabSelectedComputers.query.filter_by(Lab_ID=lab_id).all()
        computers = [c.PC_Number for c in comps]
        return jsonify({'success': True, 'computers': computers})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/lab/<int:lab_id>/add-computer', methods=['POST'])
@admin_required
def add_selected_computer(lab_id):
    data = request.json
    pc_number = data.get('pc_number')
    if not pc_number:
        return jsonify({'error': 'رقم الحاسبة مطلوب'}), 400
    try:
        existing = LabSelectedComputers.query.filter_by(Lab_ID=lab_id, PC_Number=pc_number).first()
        if existing:
            return jsonify({'success': True, 'message': 'موجودة مسبقاً'})
        new = LabSelectedComputers(Lab_ID=lab_id, PC_Number=pc_number)
        db.session.add(new)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/lab/<int:lab_id>/remove-computer', methods=['DELETE'])
@admin_required
def remove_selected_computer(lab_id):
    data = request.json
    pc_number = data.get('pc_number')
    if not pc_number:
        return jsonify({'error': 'رقم الحاسبة مطلوب'}), 400
    try:
        comp = LabSelectedComputers.query.filter_by(Lab_ID=lab_id, PC_Number=pc_number).first()
        if comp:
            db.session.delete(comp)
            db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/lab/<int:lab_id>/clear-errors', methods=['POST'])
@admin_required
def clear_lab_errors(lab_id):
    lab = Lab.query.get(lab_id)
    if not lab:
        return jsonify({'error': 'غير موجود'}), 404
    lab.computer_error = ''
    db.session.commit()
    return jsonify({'success': True})

# ------------------------------- مسارات المصادقة والإدارة -------------------------------
@app.route('/api/admin/login', methods=['POST'])
def admin_login():
    data = request.json
    password = data.get('password')
    if authenticate_admin(password):
        session['admin_logged_in'] = True
        session['is_admin'] = True
        return jsonify({'success': True})
    return jsonify({'error': 'كلمة المرور غير صحيحة'}), 401

@app.route('/api/admin/logout', methods=['POST'])
def admin_logout():
    session.pop('admin_logged_in', None)
    session.pop('is_admin', None)
    return jsonify({'success': True, 'message': 'تم تسجيل الخروج'})

@app.route('/api/admin/status', methods=['GET'])
def admin_status():
    return jsonify({'logged_in': session.get('admin_logged_in', False)})
@app.route('/api/admin/check-session', methods=['GET'])
def admin_check_session():
    return jsonify({'logged_in': session.get('admin_logged_in', False)})


# ------------------------------- نقطة النهاية الجديدة: تغيير كلمة مرور المسؤول -------------------------------
@app.route('/api/admin/change-password', methods=['POST'])
@admin_required
def change_admin_password():
    """تغيير كلمة مرور المسؤول (يتطلب تسجيل الدخول مسبقًا)"""
    data = request.json
    old_password = data.get('old_password')
    new_password = data.get('new_password')
    
    if not old_password or not new_password:
        return jsonify({'success': False, 'error': 'الرجاء إدخال كلمة المرور الحالية والجديدة'}), 400
    
    if len(new_password) < 6:
        return jsonify({'success': False, 'error': 'كلمة المرور الجديدة يجب أن تكون 6 أحرف على الأقل'}), 400
    
    if not ADMIN_PW_FILE.exists():
        return jsonify({'success': False, 'error': 'ملف كلمة المرور غير موجود'}), 500
    
    stored_hash = ADMIN_PW_FILE.read_text().strip()
    if not verify_password(old_password, stored_hash):
        return jsonify({'success': False, 'error': 'كلمة المرور الحالية غير صحيحة'}), 401
    
    new_hashed = hash_password(new_password)
    try:
        ADMIN_PW_FILE.write_text(new_hashed)
        return jsonify({'success': True, 'message': 'تم تغيير كلمة المرور بنجاح'})
    except Exception as e:
        return jsonify({'success': False, 'error': f'حدث خطأ أثناء حفظ كلمة المرور: {str(e)}'}), 500

# ------------------------------- مسارات PWA والدعم دون اتصال -------------------------------
@app.route('/manifest.json')
def manifest():
    return jsonify({
        "name": "نظام إدارة المختبرات الذكي",
        "short_name": "Smart Lab",
        "description": "نظام متكامل لإدارة مختبرات الحاسوب مع دعم العمل بدون إنترنت",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#0b1119",
        "theme_color": "#3b83f6",
        "orientation": "portrait",
        "icons": [
            {"src": "/static/icons/icon-72x72.png", "sizes": "72x72", "type": "image/png"},
            {"src": "/static/icons/icon-96x96.png", "sizes": "96x96", "type": "image/png"},
            {"src": "/static/icons/icon-128x128.png", "sizes": "128x128", "type": "image/png"},
            {"src": "/static/icons/icon-144x144.png", "sizes": "144x144", "type": "image/png"},
            {"src": "/static/icons/icon-152x152.png", "sizes": "152x152", "type": "image/png"},
            {"src": "/static/icons/icon-192x192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icons/icon-384x384.png", "sizes": "384x384", "type": "image/png"},
            {"src": "/static/icons/icon-512x512.png", "sizes": "512x512", "type": "image/png"}
        ]
    })

@app.route('/api/sync-pending', methods=['POST'])
@admin_required
def sync_pending():
    try:
        data = request.json
        operations = data.get('operations', [])
        results = []
        for op in operations:
            try:
                if op['method'] == 'POST' and '/add_lab' in op['url']:
                    lab_code = op['data'].get('lab_password')
                    if lab_code:
                        existing = Lab.query.filter_by(lab_code=lab_code).first()
                        if existing:
                            results.append({'id': op['id'], 'success': False, 'error': 'رمز المختبر موجود مسبقاً'})
                            continue
                    new_lab = Lab(
                        Lab_Name=op['data'].get('lab_name'), Supervisor=op['data'].get('supervisor'),
                        Computer_Count=int(op['data'].get('count', 0)), Number_of_seats=int(op['data'].get('seats', 0)),
                        Basic_Software=op['data'].get('software', ''), computer_error=op['data'].get('error', ''),
                        Lab_Description=op['data'].get('description', ''), lab_code=int(lab_code) if lab_code and str(lab_code).isdigit() else None
                    )
                    db.session.add(new_lab)
                    db.session.commit()
                    results.append({'id': op['id'], 'success': True})
                elif op['method'] == 'PUT' and '/update/' in op['url']:
                    lab_id = op['url'].split('/')[-2]
                    lab = Lab.query.get(lab_id)
                    if lab:
                        user_code = op['data'].get('lab_password')
                        if lab.lab_code is not None:
                            if not user_code or int(user_code) != lab.lab_code:
                                results.append({'id': op['id'], 'success': False, 'error': 'رمز خاطئ'})
                                continue
                        lab.Lab_Name = op['data'].get('lab_name', lab.Lab_Name)
                        lab.Supervisor = op['data'].get('supervisor', lab.Supervisor)
                        lab.Computer_Count = int(op['data'].get('count', lab.Computer_Count))
                        lab.Number_of_seats = int(op['data'].get('seats', lab.Number_of_seats))
                        lab.Basic_Software = op['data'].get('software', lab.Basic_Software)
                        lab.computer_error = op['data'].get('error', lab.computer_error)
                        lab.Lab_Description = op['data'].get('description', lab.Lab_Description)
                        db.session.commit()
                        results.append({'id': op['id'], 'success': True})
                    else:
                        results.append({'id': op['id'], 'success': False, 'error': 'Lab not found'})
                elif op['method'] == 'DELETE' and '/delete/' in op['url']:
                    lab_id = op['url'].split('/')[-2]
                    lab = Lab.query.get(lab_id)
                    if lab:
                        user_code = op['data'].get('lab_code_delete')
                        if lab.lab_code is not None:
                            if not user_code or int(user_code) != lab.lab_code:
                                results.append({'id': op['id'], 'success': False, 'error': 'رمز خاطئ'})
                                continue
                        db.session.delete(lab)
                        db.session.commit()
                        results.append({'id': op['id'], 'success': True})
                    else:
                        results.append({'id': op['id'], 'success': False, 'error': 'Lab not found'})
                else:
                    results.append({'id': op['id'], 'success': False, 'error': 'Unsupported operation'})
            except Exception as e:
                results.append({'id': op['id'], 'success': False, 'error': str(e)})
        return jsonify({'success': True, 'results': results})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/offline-data', methods=['GET'])
def get_offline_data():
    try:
        labs = Lab.query.all()
        lab_list = [{'Lab_ID': l.Lab_ID, 'Lab_Name': l.Lab_Name, 'Supervisor': l.Supervisor,
                    'Computer_Count': l.Computer_Count, 'Number_of_seats': l.Number_of_seats,
                    'Basic_Software': l.Basic_Software, 'computer_error': l.computer_error,
                    'Lab_Description': l.Lab_Description, 'lab_code': l.lab_code} for l in labs]
        subjects = []
        conn = get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT Subject_ID, Subject_Name, Stage, Course, Theory_Hours, Practical_Hours, Teacher_Name, Practical_Teacher, Lab_ID FROM Subjects")
                rows = cursor.fetchall()
                for row in rows:
                    subjects.append({'Subject_ID': row[0], 'Subject_Name': row[1], 'Stage': row[2], 'Course': row[3],
                                    'Theory_Hours': row[4], 'Practical_Hours': row[5], 'Teacher_Name': row[6],
                                    'Practical_Teacher': row[7], 'Lab_ID': row[8]})
            except Exception as e:
                print(f"خطأ في جلب المواد: {e}")
            finally:
                conn.close()
        return jsonify({'success': True, 'labs': lab_list, 'subjects': subjects})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/offline-sync-status', methods=['GET'])
def offline_sync_status():
    return jsonify({'server_time': datetime.now().isoformat(), 'status': 'online', 
                   'features': {'offline_support': True, 'auto_sync': True, 'background_sync': True}})

# ------------------------------- دوال إنشاء الجدول الافتراضي -------------------------------
def create_default_schedule_if_empty():
    if SmartSchedule.query.count() == 0:
        print("⚠️ لا توجد بيانات في جدول SmartSchedule، سيتم إنشاء جدول افتراضي...")
        days = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
        time_slots = ['08:00-10:00', '10:00-12:00', '12:00-14:00', '14:00-16:00']
        total_cells = len(days) * len(time_slots)
        
        for stage in [1, 2]:
            for semester in [1, 2]:
                subjects = Subject.query.filter_by(Stage=stage, Course=semester).all()
                if not subjects:
                    print(f"⚠️ لا توجد مواد للمرحلة {stage} الفصل {semester}، تخطي.")
                    continue
                for section in ['A', 'B']:
                    for cell_index in range(total_cells):
                        subject = subjects[cell_index % len(subjects)]
                        day = days[cell_index % len(days)]
                        time_slot = time_slots[(cell_index // len(days)) % len(time_slots)]
                        new_entry = SmartSchedule(
                            stage=stage, section=section, day=day, time_slot=time_slot,
                            subject_id=subject.Subject_ID, subject_name=subject.Subject_Name,
                            teacher=subject.Teacher_Name or subject.Practical_Teacher or 'غير محدد'
                        )
                        db.session.add(new_entry)
        db.session.commit()
        print("✅ تم إنشاء جدول ذكي كامل لجميع المراحل والفصول")

@app.route('/api/schedule/redistribute', methods=['POST'])
@admin_required
def redistribute_schedule():
    data = request.json
    stage = data.get('stage')
    if not stage:
        return jsonify({'error': 'المرحلة مطلوبة'}), 400
    try:
        # الحصول على قائمة المواد الفريدة للمرحلة (دون تكرار)
        existing_entries = SmartSchedule.query.filter_by(stage=stage).all()
        if not existing_entries:
            return jsonify({'success': False, 'error': 'لا توجد مواد مجدولة'}), 400
        
        # استخراج المواد الفريدة (قد تكون مكررة في الجدول القديم)
        subjects_map = {}
        for entry in existing_entries:
            key = entry.subject_id
            if key not in subjects_map:
                subjects_map[key] = {
                    'subject_id': entry.subject_id,
                    'subject_name': entry.subject_name,
                    'teacher': entry.teacher
                }
        subjects_list = list(subjects_map.values())
        
        # حذف الجدول القديم للمرحلة
        SmartSchedule.query.filter_by(stage=stage).delete()
        
        days = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
        time_slots = ['08:00-10:00', '10:00-12:00', '12:00-14:00', '14:00-16:00']
        total_cells = len(days) * len(time_slots)
        
        for section in ['A', 'B']:
            for cell_index in range(total_cells):
                subject = subjects_list[cell_index % len(subjects_list)]
                day = days[cell_index % len(days)]
                time_slot = time_slots[(cell_index // len(days)) % len(time_slots)]
                new_entry = SmartSchedule(
                    stage=stage, section=section, day=day, time_slot=time_slot,
                    subject_id=subject['subject_id'], subject_name=subject['subject_name'],
                    teacher=subject['teacher']
                )
                db.session.add(new_entry)
        
        db.session.commit()
        return jsonify({
            'success': True, 
            'message': f'تم إعادة توزيع {len(subjects_list)} مادة على {total_cells} حصة لكل شعبة'
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@app.before_request
def refresh_session():
    if session.get('admin_logged_in'):
        session.permanent = True
        session.modified = True

@app.route('/api/schedule/resolve-conflicts', methods=['POST'])
@admin_required
def resolve_conflicts():
    data = request.json
    stage = data.get('stage')
    if not stage:
        return jsonify({'error': 'المرحلة مطلوبة'}), 400
    try:
        # جلب المواد الفريدة لهذه المرحلة (بدون تكرار)
        subjects = Subject.query.filter_by(Stage=stage).all()
        if not subjects:
            return jsonify({'success': False, 'error': f'لا توجد مواد للمرحلة {stage}'}), 400

        # إزالة جميع مدخلات الجدول الحالية لهذه المرحلة
        SmartSchedule.query.filter_by(stage=stage).delete()

        days = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
        time_slots = ['08:00-10:00', '10:00-12:00', '12:00-14:00', '14:00-16:00']
        total_cells = len(days) * len(time_slots)  # 20 خلية
        num_subjects = len(subjects)

        # توزيع المواد على الخلايا بشكل دوري لتغطية جميع الأيام
        for section in ['A', 'B']:
            for idx, subject in enumerate(subjects):
                # اختيار خلية فريدة لكل مادة بناءً على ترتيبها
                cell_index = idx % total_cells
                day_index = cell_index // len(time_slots)
                time_index = cell_index % len(time_slots)
                day = days[day_index]
                time_slot = time_slots[time_index]

                new_entry = SmartSchedule(
                    stage=stage,
                    section=section,
                    day=day,
                    time_slot=time_slot,
                    subject_id=subject.Subject_ID,
                    subject_name=subject.Subject_Name,
                    teacher=subject.Teacher_Name or subject.Practical_Teacher or 'غير محدد'
                )
                db.session.add(new_entry)

        db.session.commit()
        return jsonify({'success': True, 'message': f'تم حل التضارب للمرحلة {stage} بنجاح'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

# ------------------------------- تشغيل التطبيق -------------------------------
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        if Lab.query.count() == 0:
            demo_labs = [
                ("مختبر البرمجة (1)", "د. ايناس شحاذة", 25, 25,
                 "Visual Studio, VS Code, Python, C++", "مختبر برمجة", 101),
                ("مختبر قواعد البيانات (2)", "م.د. محمد خوام", 30, 30,
                 "SQL Server, MySQL, Oracle", "مختبر قواعد بيانات", 102),
                ("مختبر الشبكات (3)", "م.م وسام حسن", 20, 20,
                 "Cisco Packet Tracer, Wireshark", "مختبر شبكات", 103),
                ("مختبر الذكاء الاصطناعي (4)", "م. عماد مجيد", 25, 25,
                 "TensorFlow, PyTorch, Python", "مختبر ذكاء اصطناعي", 104),
            ]
            for name, sup, comp, seats, sw, desc, code in demo_labs:
                lab = Lab(Lab_Name=name, Supervisor=sup, Computer_Count=comp,
                          Number_of_seats=seats, Basic_Software=sw,
                          Lab_Description=desc, lab_code=code)
                db.session.add(lab)
            db.session.commit()
            print("✅ تم إضافة بيانات تجريبية للمختبرات.")
        create_default_schedule_if_empty()
    
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    app.run(host='127.0.0.1', port=5000, debug=debug_mode, use_reloader=False)