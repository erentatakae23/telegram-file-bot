import os
import logging
import zipfile
import shutil
from io import BytesIO
from PIL import Image
import PyPDF2
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
import fitz
from telegram import Update, InputFile, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application, 
    CommandHandler, 
    MessageHandler, 
    filters, 
    ContextTypes,
    ConversationHandler
)

# پشتیبانی از فایل .env برای توسعه محلی
try:
    from dotenv import load_dotenv
    load_dotenv()
    logging.info("✅ فایل .env بارگذاری شد")
except ImportError:
    logging.info("ℹ️ python-dotenv نصب نیست، از متغیرهای محیطی سیستم استفاده می‌شود")

# تنظیمات پیشرفته لاگ
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', 
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('bot_errors.log', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

# دریافت توکن از متغیر محیطی - روش ایمن
TOKEN = os.environ.get('BOT_TOKEN')
if not TOKEN:
    logger.error("❌ خطا: متغیر محیطی BOT_TOKEN تنظیم نشده است!")
    logger.error("💡 برای تست محلی:")
    logger.error("  1. pip install python-dotenv")
    logger.error("  2. فایل .env با محتوای BOT_TOKEN=توکن_شما ایجاد کنید")
    logger.error("🌐 برای سرور:")
    logger.error("  1. متغیر محیطی BOT_TOKEN را تنظیم کنید")
    exit(1)

# حالت‌های گفتگو
SELECTING_ACTION, PROCESSING, WAITING_FILENAME = range(3)

# تنظیمات
TEMP_DIR = "temp_files"
MAX_IMAGES = 50
MAX_PDFS = 10
os.makedirs(TEMP_DIR, exist_ok=True)

# صفحه کلید اصلی
MAIN_KEYBOARD = [
    ["عکس به PDF", "عکس به ZIP"],
    ["ادغام PDF", "استخراج ZIP"],
    ["PDF به عکس", "لغو"]
]

def get_user_dir(user_id):
    """ایجاد پوشه مخصوص کاربر"""
    user_dir = os.path.join(TEMP_DIR, str(user_id))
    os.makedirs(user_dir, exist_ok=True)
    return user_dir

async def cleanup_user_data(context, user_id):
    """پاک کردن داده‌های کاربر با مدیریت خطا"""
    try:
        user_dir = get_user_dir(user_id)
        if os.path.exists(user_dir):
            shutil.rmtree(user_dir, ignore_errors=True)
        if context.user_data:
            context.user_data.clear()
        logger.info(f"✅ داده‌های کاربر {user_id} پاک شد")
    except Exception as e:
        logger.error(f"❌ خطا در پاک کردن داده‌های کاربر {user_id}: {e}")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """دستور شروع ربات"""
    try:
        user = update.message.from_user
        logger.info(f"🚀 کاربر {user.id} ({user.first_name}) ربات را شروع کرد")
        
        await cleanup_user_data(context, user.id)
        
        welcome_text = (
            f"سلام {user.first_name}!\n\n"
            "🤖 به ربات تبدیل فایل خوش آمدید!\n\n"
            "📋 من می‌توانم:\n"
            "• 📸 عکس‌ها را به PDF تبدیل کنم\n"
            "• 📦 عکس‌ها را به ZIP تبدیل کنم\n"
            "• 📄 فایل‌های PDF را ادغام کنم\n"
            "• 📂 فایل‌های ZIP را استخراج کنم\n"
            "• 🖼️ PDF را به عکس تبدیل کنم\n\n"
            "لطفاً ابتدا نوع عملیات مورد نظر خود را انتخاب کنید:"
        )
        
        await update.message.reply_text(
            welcome_text,
            reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True),
            parse_mode='HTML'
        )
        
        return SELECTING_ACTION
        
    except Exception as e:
        logger.error(f"❌ خطا در دستور start: {e}")
        await update.message.reply_text("⚠️ متأسفانه خطایی رخ داده است. لطفاً مجدداً تلاش کنید.")
        return ConversationHandler.END

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """دستور راهنما"""
    try:
        help_text = (
            "📖 <b>راهنمای استفاده از ربات:</b>\n\n"
            "1. ✅ ابتدا نوع عملیات مورد نظر خود را انتخاب کنید\n"
            "2. 📤 سپس فایل‌های خود را ارسال کنید\n"
            "3. 📝 در صورت نیاز نام دلخواه برای فایل خروجی وارد کنید\n\n"
            "🔧 <b>عملیات‌های قابل انجام:</b>\n"
            "• 📸 به PDF: ارسال عکس (حداکثر 50 عکس)\n"
            "• 📸 به ZIP: ارسال عکس (حداکثر 50 عکس)\n"
            "• 📄 ادغام PDF: ارسال PDF (حداکثر 10 فایل)\n"
            "• 📂 استخراج ZIP: ارسال یک فایل ZIP\n"
            "• 🖼️ PDF به عکس: ارسال یک فایل PDF\n\n"
            "🔄 برای شروع مجدد: /start\n"
            "❌ برای لغو عملیات: /cancel\n"
            "❓ برای راهنمایی: /help"
        )
        
        await update.message.reply_text(help_text, parse_mode='HTML')
        
    except Exception as e:
        logger.error(f"❌ خطا در دستور help: {e}")

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """دستور لغو"""
    try:
        user = update.message.from_user
        logger.info(f"⏹️ کاربر {user.id} عملیات را لغو کرد")
        
        await update.message.reply_text(
            "❌ عملیات لغو شد. برای شروع مجدد /start را ارسال کنید.",
            reply_markup=ReplyKeyboardRemove()
        )
        
        await cleanup_user_data(context, user.id)
        return ConversationHandler.END
        
    except Exception as e:
        logger.error(f"❌ خطا در دستور cancel: {e}")
        return ConversationHandler.END

async def handle_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """مدیریت انتخاب کاربر"""
    try:
        user = update.message.from_user
        user_choice = update.message.text
        
        user_dir = get_user_dir(user.id)
        context.user_data['action'] = user_choice
        context.user_data['user_id'] = user.id
        
        logger.info(f"🎯 کاربر {user.id} عمل '{user_choice}' را انتخاب کرد")
        
        if user_choice == "عکس به PDF":
            await update.message.reply_text(
                "✅ <b>حالت 'تبدیل عکس به PDF' فعال شد</b>\n\n"
                f"📸 لطفاً یک یا چند عکس ارسال کنید (حداکثر {MAX_IMAGES} عکس).\n"
                "📤 پس از ارسال همه عکس‌ها, /done را تایپ کنید تا عکس‌ها به PDF تبدیل شوند.",
                reply_markup=ReplyKeyboardRemove(),
                parse_mode='HTML'
            )
            context.user_data['expected_files'] = 'images'
            context.user_data['image_count'] = 0
            return PROCESSING
            
        elif user_choice == "عکس به ZIP":
            await update.message.reply_text(
                "✅ <b>حالت 'تبدیل عکس به ZIP' فعال شد</b>\n\n"
                f"📸 لطفاً یک یا چند عکس ارسال کنید (حداکثر {MAX_IMAGES} عکس).\n"
                "📤 پس از ارسال همه عکس‌ها, /done را تایپ کنید تا عکس‌ها به ZIP تبدیل شوند.",
                reply_markup=ReplyKeyboardRemove(),
                parse_mode='HTML'
            )
            context.user_data['expected_files'] = 'images'
            context.user_data['image_count'] = 0
            return PROCESSING
            
        elif user_choice == "ادغام PDF":
            await update.message.reply_text(
                "✅ <b>حالت 'ادغام PDF' فعال شد</b>\n\n"
                f"📄 لطفاً فایل‌های PDF را یکی یکی ارسال کنید (حداکثر {MAX_PDFS} فایل).\n"
                "📤 پس از ارسال همه فایل‌ها, /done را تایپ کنید تا PDFها ادغام شوند.",
                reply_markup=ReplyKeyboardRemove(),
                parse_mode='HTML'
            )
            context.user_data['expected_files'] = 'pdfs'
            context.user_data['pdf_count'] = 0
            return PROCESSING
            
        elif user_choice == "استخراج ZIP":
            await update.message.reply_text(
                "✅ <b>حالت 'استخراج ZIP' فعال شد</b>\n\n"
                "📂 لطفاً یک فایل ZIP ارسال کنید.",
                reply_markup=ReplyKeyboardRemove(),
                parse_mode='HTML'
            )
            context.user_data['expected_files'] = 'single_zip'
            return PROCESSING
            
        elif user_choice == "PDF به عکس":
            await update.message.reply_text(
                "✅ <b>حالت 'تبدیل PDF به عکس' فعال شد</b>\n\n"
                "📄 لطفاً یک فایل PDF ارسال کنید.",
                reply_markup=ReplyKeyboardRemove(),
                parse_mode='HTML'
            )
            context.user_data['expected_files'] = 'single_pdf'
            return PROCESSING
            
        elif user_choice == "لغو":
            return await cancel(update, context)
        
        else:
            await update.message.reply_text(
                "⚠️ گزینه نامعتبر. لطفاً از بین گزینه‌های موجود انتخاب کنید.",
                reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True)
            )
            return SELECTING_ACTION
            
    except Exception as e:
        logger.error(f"❌ خطا در مدیریت انتخاب: {e}")
        await update.message.reply_text("⚠️ خطایی رخ داده است. لطفاً مجدداً تلاش کنید.")
        return SELECTING_ACTION

async def handle_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """مدیریت دریافت فایل‌ها"""
    try:
        user = update.message.from_user
        user_dir = get_user_dir(user.id)
        expected_files = context.user_data.get('expected_files', '')
        
        logger.info(f"📥 کاربر {user.id} فایل ارسال کرد (انتظار: {expected_files})")
        
        if update.message.document:
            file = await update.message.document.get_file()
            file_name = update.message.document.file_name or "file"
            file_extension = file_name.split('.')[-1].lower()
            
            # بررسی نوع فایل
            if expected_files == 'images' and file_extension not in ['jpg', 'jpeg', 'png']:
                await update.message.reply_text("❌ لطفاً فقط عکس ارسال کنید.")
                return PROCESSING
            elif expected_files == 'pdfs' and file_extension != 'pdf':
                await update.message.reply_text("❌ لطفاً فقط فایل PDF ارسال کنید.")
                return PROCESSING
            elif expected_files == 'single_zip' and file_extension != 'zip':
                await update.message.reply_text("❌ لطفاً فقط فایل ZIP ارسال کنید.")
                return PROCESSING
            elif expected_files == 'single_pdf' and file_extension != 'pdf':
                await update.message.reply_text("❌ لطفاً فقط فایل PDF ارسال کنید.")
                return PROCESSING
            
            # بررسی محدودیت تعداد
            if expected_files == 'pdfs':
                pdf_count = context.user_data.get('pdf_count', 0)
                if pdf_count >= MAX_PDFS:
                    await update.message.reply_text(
                        f"⚠️ شما حداکثر تعداد مجاز ({MAX_PDFS} فایل PDF) را ارسال کرده‌اید.\n"
                        "✅ لطفاً /done را تایپ کنید."
                    )
                    return PROCESSING
                pdf_count += 1
                context.user_data['pdf_count'] = pdf_count
            
            # ذخیره فایل
            file_path = os.path.join(user_dir, file_name)
            await file.download_to_drive(file_path)
            
            if 'files' not in context.user_data:
                context.user_data['files'] = []
            context.user_data['files'].append(file_path)
            
            # ارسال پیام مناسب
            if expected_files == 'pdfs':
                pdf_count = context.user_data.get('pdf_count', 0)
                await update.message.reply_text(
                    f"✅ فایل PDF {pdf_count} از {MAX_PDFS} دریافت شد.\n"
                    "📤 /done را بزنید تا PDFها ادغام شوند."
                )
            else:
                await update.message.reply_text(f"✅ فایل {file_name} دریافت شد.")
            
            if expected_files in ['single_zip', 'single_pdf']:
                return await done_receiving(update, context)
            
        elif update.message.photo:
            if expected_files not in ['images']:
                await update.message.reply_text(
                    "❌ در حال حاضر نمی‌توانم عکس دریافت کنم.\n"
                    "✅ لطفاً از منوی اصلی عملیات مناسب را انتخاب کنید."
                )
                return PROCESSING
            
            # بررسی تعداد عکس‌ها
            image_count = context.user_data.get('image_count', 0)
            if image_count >= MAX_IMAGES:
                await update.message.reply_text(
                    f"⚠️ شما حداکثر تعداد مجاز ({MAX_IMAGES} عکس) را ارسال کرده‌اید.\n"
                    "✅ لطفاً /done را تایپ کنید."
                )
                return PROCESSING
            
            # دریافت عکس
            photo = update.message.photo[-1]
            file = await photo.get_file()
            
            image_count += 1
            context.user_data['image_count'] = image_count
            
            file_name = f"photo_{image_count}.jpg"
            file_path = os.path.join(user_dir, file_name)
            
            await file.download_to_drive(file_path)
            
            if 'files' not in context.user_data:
                context.user_data['files'] = []
            context.user_data['files'].append(file_path)
            
            action = context.user_data.get('action', '')
            action_text = "به PDF تبدیل شوند" if action == "عکس به PDF" else "به ZIP تبدیل شوند"
            
            await update.message.reply_text(
                f"✅ عکس {image_count} از {MAX_IMAGES} دریافت شد.\n"
                f"📤 /done را بزنید تا عکس‌ها {action_text}."
            )
        
        else:
            await update.message.reply_text("❌ لطفاً یک فایل معتبر ارسال کنید.")
        
        return PROCESSING
        
    except Exception as e:
        logger.error(f"❌ خطا در دریافت فایل: {e}")
        await update.message.reply_text("⚠️ خطایی در دریافت فایل رخ داده است. لطفاً مجدداً تلاش کنید.")
        return PROCESSING

async def done_receiving(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """اتمام دریافت فایل‌ها"""
    try:
        user = update.message.from_user
        action = context.user_data.get('action', '')
        expected_files = context.user_data.get('expected_files', '')
        
        logger.info(f"✅ کاربر {user.id} دریافت فایل‌ها را تمام کرد ({action})")
        
        if 'files' not in context.user_data or not context.user_data['files']:
            await update.message.reply_text(
                "❌ هیچ فایلی دریافت نکرده‌اید.\n✅ لطفاً ابتدا فایل‌ها را ارسال کنید.",
                reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True)
            )
            return SELECTING_ACTION
        
        files_count = len(context.user_data['files'])
        if expected_files in ['single_zip', 'single_pdf'] and files_count > 1:
            await update.message.reply_text(
                "❌ فقط می‌توانید یک فایل ارسال کنید.\n✅ لطفاً مجدداً شروع کنید.",
                reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True)
            )
            await cleanup_user_data(context, user.id)
            return SELECTING_ACTION
        
        # پردازش خودکار برای عملیات‌های بدون نیاز به نام
        if action in ["استخراج ZIP", "PDF به عکس"]:
            return await process_auto_filename(update, context)
        
        await update.message.reply_text(
            "🎉 فایل‌ها با موفقیت دریافت شدند.\n\n"
            "📝 لطفاً یک نام برای فایل خروجی وارد کنید (بدون پسوند):",
            reply_markup=ReplyKeyboardRemove()
        )
        
        return WAITING_FILENAME
        
    except Exception as e:
        logger.error(f"❌ خطا در اتمام دریافت: {e}")
        await update.message.reply_text("⚠️ خطایی رخ داده است. لطفاً مجدداً تلاش کنید.")
        return SELECTING_ACTION

async def process_auto_filename(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """پردازش خودکار بدون نیاز به نام فایل"""
    try:
        user = update.message.from_user
        action = context.user_data.get('action', '')
        files = context.user_data.get('files', [])
        user_dir = get_user_dir(user.id)
        
        logger.info(f"⚡ پردازش خودکار برای کاربر {user.id} ({action})")
        
        if action == "استخراج ZIP":
            extracted_files = await extract_zip(files[0], user_dir)
            if not extracted_files:
                await update.message.reply_text("❌ فایل ZIP خالی است یا قابل استخراج نیست.")
            else:
                for file_path in extracted_files:
                    file_name = os.path.basename(file_path)
                    await update.message.reply_document(
                        document=InputFile(open(file_path, 'rb'), filename=file_name),
                        caption="✅ فایل استخراج شده از ZIP"
                    )
                
        elif action == "PDF به عکس":
            images = await convert_pdf_to_images(files[0], user_dir)
            for img_path in images:
                await update.message.reply_photo(
                    photo=InputFile(open(img_path, 'rb')),
                    caption="✅ صفحه تبدیل شده از PDF"
                )
        
        await cleanup_user_data(context, user.id)
        
        await update.message.reply_text(
            "🎉 عملیات با موفقیت انجام شد!\n🔄 برای شروع مجدد /start را ارسال کنید.",
            reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True)
        )
        
        return SELECTING_ACTION
        
    except Exception as e:
        logger.error(f"❌ خطا در پردازش خودکار: {e}")
        await update.message.reply_text(
            "❌ متأسفانه در پردازش فایل‌ها خطایی رخ داده است.\n✅ لطفاً مجدداً تلاش کنید.",
            reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True)
        )
        
        await cleanup_user_data(context, user.id)
        return SELECTING_ACTION

async def process_filename(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """پردازش با نام فایل دلخواه"""
    try:
        user = update.message.from_user
        filename = update.message.text
        action = context.user_data.get('action', '')
        files = context.user_data.get('files', [])
        user_dir = get_user_dir(user.id)
        
        logger.info(f"📝 کاربر {user.id} نام '{filename}' را انتخاب کرد ({action})")
        
        if action == "عکس به PDF":
            output_path = os.path.join(user_dir, f"{filename}.pdf")
            await convert_images_to_pdf(files, output_path)
            await update.message.reply_document(
                document=InputFile(open(output_path, 'rb'), filename=f"{filename}.pdf"),
                caption="✅ فایل PDF شما آماده است!"
            )
            
        elif action == "عکس به ZIP":
            output_path = os.path.join(user_dir, f"{filename}.zip")
            await convert_images_to_zip(files, output_path)
            await update.message.reply_document(
                document=InputFile(open(output_path, 'rb'), filename=f"{filename}.zip"),
                caption="✅ فایل ZIP شما آماده است!"
            )
            
        elif action == "ادغام PDF":
            output_path = os.path.join(user_dir, f"{filename}.pdf")
            await merge_pdfs(files, output_path)
            await update.message.reply_document(
                document=InputFile(open(output_path, 'rb'), filename=f"{filename}.pdf"),
                caption="✅ فایل PDF ادغام شده شما آماده است!"
            )
        
        await cleanup_user_data(context, user.id)
        
        await update.message.reply_text(
            "🎉 عملیات با موفقیت انجام شد!\n🔄 برای شروع مجدد /start را ارسال کنید.",
            reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True)
        )
        
        return SELECTING_ACTION
        
    except Exception as e:
        logger.error(f"❌ خطا در پردازش نام فایل: {e}")
        await update.message.reply_text(
            "❌ متأسفانه در پردازش فایل‌ها خطایی رخ داده است.\n✅ لطفاً مجدداً تلاش کنید.",
            reply_markup=ReplyKeyboardMarkup(MAIN_KEYBOARD, one_time_keyboard=True, resize_keyboard=True)
        )
        
        await cleanup_user_data(context, user.id)
        return SELECTING_ACTION

# توابع تبدیل فایل‌ها
async def convert_images_to_pdf(image_paths, output_path):
    """تبدیل عکس‌ها به PDF"""
    try:
        image_paths.sort()
        
        if len(image_paths) == 1:
            image = Image.open(image_paths[0])
            if image.mode == 'RGBA':
                image = image.convert('RGB')
            image.save(output_path, "PDF", resolution=100.0)
        else:
            buffer = BytesIO()
            c = canvas.Canvas(buffer, pagesize=letter)
            
            for image_path in image_paths:
                img = Image.open(image_path)
                width, height = img.size
                c.setPageSize((width, height))
                c.drawImage(image_path, 0, 0, width, height)
                c.showPage()
                
            c.save()
            
            with open(output_path, 'wb') as f:
                f.write(buffer.getvalue())
                
        logger.info(f"✅ تبدیل {len(image_paths)} عکس به PDF موفقیت آمیز بود")
        
    except Exception as e:
        logger.error(f"❌ خطا در تبدیل عکس به PDF: {e}")
        raise

async def convert_images_to_zip(image_paths, output_path):
    """تبدیل عکس‌ها به ZIP"""
    try:
        with zipfile.ZipFile(output_path, 'w') as zipf:
            for i, image_path in enumerate(image_paths):
                arcname = f"image_{i+1}.{image_path.split('.')[-1]}"
                zipf.write(image_path, arcname)
                
        logger.info(f"✅ تبدیل {len(image_paths)} عکس به ZIP موفقیت آمیز بود")
        
    except Exception as e:
        logger.error(f"❌ خطا در تبدیل عکس به ZIP: {e}")
        raise

async def merge_pdfs(pdf_paths, output_path):
    """ادغام PDFها"""
    try:
        merger = PyPDF2.PdfMerger()
        
        for pdf_path in pdf_paths:
            merger.append(pdf_path)
            
        merger.write(output_path)
        merger.close()
        
        logger.info(f"✅ ادغام {len(pdf_paths)} فایل PDF موفقیت آمیز بود")
        
    except Exception as e:
        logger.error(f"❌ خطا در ادغام PDF: {e}")
        raise

async def extract_zip(zip_path, output_dir):
    """استخراج فایل ZIP"""
    try:
        extracted_files = []
        
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(output_dir)
            
            for file_name in zip_ref.namelist():
                file_path = os.path.join(output_dir, file_name)
                if os.path.isfile(file_path):
                    extracted_files.append(file_path)
                    
        logger.info(f"✅ استخراج {len(extracted_files)} فایل از ZIP موفقیت آمیز بود")
        return extracted_files
        
    except Exception as e:
        logger.error(f"❌ خطا در استخراج ZIP: {e}")
        raise

async def convert_pdf_to_images(pdf_path, output_dir):
    """تبدیل PDF به عکس"""
    try:
        images = []
        doc = fitz.open(pdf_path)
        
        for page_num in range(len(doc)):
            page = doc.load_page(page_num)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
            img_path = os.path.join(output_dir, f"page_{page_num+1}.png")
            pix.save(img_path)
            images.append(img_path)
            
        doc.close()
        
        logger.info(f"✅ تبدیل {len(images)} صفحه PDF به عکس موفقیت آمیز بود")
        return images
        
    except Exception as e:
        logger.error(f"❌ خطا در تبدیل PDF به عکس: {e}")
        raise

def main():
    """تابع اصلی اجرای ربات"""
    try:
        logger.info("🚀 شروع به راه‌اندازی ربات تلگرام...")
        
        # ایجاد برنامه
        application = Application.builder().token(TOKEN).build()
        
        # ایجاد ConversationHandler
        conv_handler = ConversationHandler(
            entry_points=[CommandHandler('start', start)],
            states={
                SELECTING_ACTION: [
                    MessageHandler(filters.TEXT & ~filters.COMMAND, handle_selection)
                ],
                PROCESSING: [
                    MessageHandler(filters.Document.ALL | filters.PHOTO, handle_files),
                    CommandHandler('done', done_receiving)
                ],
                WAITING_FILENAME: [
                    MessageHandler(filters.TEXT & ~filters.COMMAND, process_filename)
                ]
            },
            fallbacks=[
                CommandHandler('cancel', cancel), 
                CommandHandler('help', help_command),
                CommandHandler('start', start)
            ],
            per_user=True,
            per_chat=True
        )
        
        # اضافه کردن handlerها
        application.add_handler(conv_handler)
        application.add_handler(CommandHandler('help', help_command))
        application.add_handler(CommandHandler('cancel', cancel))
        
        logger.info("✅ ربات راه‌اندازی شد و آماده دریافت پیام است...")
        
        # اجرای ربات
        application.run_polling(
            poll_interval=1.0,
            timeout=30,
            drop_pending_updates=True,
            allowed_updates=['message']
        )
        
    except Exception as e:
        logger.error(f"❌ خطای بحرانی در ربات: {e}")
    finally:
        logger.info("⏹️ ربات متوقف شد")

if __name__ == '__main__':
    main()