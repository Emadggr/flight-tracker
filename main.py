import os
import json
import time
import requests
import schedule
import logging
from datetime import datetime
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# =============================================
#  إعدادات - غير البيانات دي بتاعتك
# =============================================
WHATSAPP_PHONE = os.environ.get("WHATSAPP_PHONE", "201221178448")  # رقمك بالكود الدولي
CALLMEBOT_APIKEY = os.environ.get("CALLMEBOT_APIKEY", "9512957")  # من callmebot.com

# رحلات تريد متابعتها - أضف أو عدّل
FLIGHTS_TO_TRACK = [
    {
        "id": "flight_1",
        "origin": "CAI",       # مطار القاهرة
        "destination": "ATH",  # مطار أثينا
        "date": "2026-04-04",  # تاريخ السفر
        "passengers": 1,
        "label": "القاهرة → أثينا"
    },
    # أضف رحلات تانية هنا لو عايز
    # {
    #     "id": "flight_2",
    #     "origin": "CAI",
    #     "destination": "SKG",
    #     "date": "2025-09-01",
    #     "passengers": 1,
    #     "label": "القاهرة → تسالونيكي"
    # },
]

# ملف حفظ الأسعار
PRICES_FILE = "prices.json"

# نسبة التغيير اللي يبعت عندها تنبيه (%)
ALERT_THRESHOLD_PERCENT = 2

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("tracker.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)


# =============================================
#  جلب السعر من موقع Aegean Air
# =============================================
def get_aegean_price(origin, destination, date, passengers=1):
    """يفتح موقع Aegean ويجيب أرخص سعر للرحلة"""
    url = (
        f"https://en.aegeanair.com/flight-tickets/cheap-flights/"
        f"from-{origin.lower()}-to-{destination.lower()}/"
    )

    chrome_options = Options()
    chrome_options.add_argument("--headless")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )

    driver = None
    try:
        driver = webdriver.Chrome(options=chrome_options)
        log.info(f"🔍 بفحص سعر: {origin} → {destination} بتاريخ {date}")

        # URL البحث المباشر
        search_url = (
            f"https://en.aegeanair.com/booking/select-flights/"
            f"?origin={origin}&destination={destination}"
            f"&outboundDate={date}&adults={passengers}"
            f"&cabinClass=economy&isOneWay=true"
        )
        driver.get(search_url)

        # انتظر تحميل نتائج الرحلات
        wait = WebDriverWait(driver, 30)
        try:
            # انتظر ظهور الأسعار
            price_elements = wait.until(
                EC.presence_of_all_elements_located(
                    (By.CSS_SELECTOR, "[data-testid='flight-price'], .price-amount, .fare-price")
                )
            )
            time.sleep(3)  # انتظر كمان شوية للتحميل الكامل

            prices = []
            for el in driver.find_elements(By.CSS_SELECTOR,
                "[data-testid='flight-price'], .price-amount, .fare-price, "
                "[class*='price'], [class*='Price']"):
                text = el.text.strip().replace("€", "").replace(",", "").replace(" ", "")
                if text and text.replace(".", "").isdigit():
                    prices.append(float(text))

            if prices:
                min_price = min(prices)
                log.info(f"✅ أرخص سعر: €{min_price}")
                return min_price
            else:
                log.warning("⚠️ مش لاقي أسعار في الصفحة")
                return None

        except Exception as e:
            log.error(f"❌ مش قادر يحمل الأسعار: {e}")
            # حاول تجيب الصفحة كـ HTML وتحللها
            soup = BeautifulSoup(driver.page_source, "html.parser")
            price_tags = soup.find_all(string=lambda t: t and "€" in t)
            prices = []
            for tag in price_tags:
                clean = tag.replace("€", "").strip().replace(",", "")
                try:
                    prices.append(float(clean))
                except ValueError:
                    pass
            if prices:
                return min(prices)
            return None

    except Exception as e:
        log.error(f"❌ خطأ في المتصفح: {e}")
        return None
    finally:
        if driver:
            driver.quit()


# =============================================
#  حفظ وقراءة الأسعار
# =============================================
def load_prices():
    if os.path.exists(PRICES_FILE):
        with open(PRICES_FILE, "r") as f:
            return json.load(f)
    return {}


def save_prices(prices):
    with open(PRICES_FILE, "w") as f:
        json.dump(prices, f, ensure_ascii=False, indent=2)


# =============================================
#  إرسال تنبيه واتساب عبر CallMeBot
# =============================================
def send_whatsapp_alert(message):
    try:
        url = "https://api.callmebot.com/whatsapp.php"
        params = {
            "phone": WHATSAPP_PHONE,
            "text": message,
            "apikey": CALLMEBOT_APIKEY
        }
        response = requests.get(url, params=params, timeout=10)
        if response.status_code == 200:
            log.info("✅ تم إرسال رسالة الواتساب")
        else:
            log.error(f"❌ فشل إرسال الواتساب: {response.status_code}")
    except Exception as e:
        log.error(f"❌ خطأ في الواتساب: {e}")


# =============================================
#  المنطق الرئيسي للفحص
# =============================================
def check_prices():
    log.info("=" * 50)
    log.info(f"🕐 بدء الفحص: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    log.info("=" * 50)

    saved_prices = load_prices()

    for flight in FLIGHTS_TO_TRACK:
        flight_id = flight["id"]
        label = flight["label"]

        new_price = get_aegean_price(
            flight["origin"],
            flight["destination"],
            flight["date"],
            flight["passengers"]
        )

        if new_price is None:
            log.warning(f"⚠️ {label}: مش قادر يجيب السعر")
            continue

        old_price = saved_prices.get(flight_id, {}).get("price")

        if old_price is None:
            # أول مرة نشوف السعر ده
            log.info(f"📌 {label}: تم تسجيل السعر الأول €{new_price}")
            saved_prices[flight_id] = {
                "price": new_price,
                "label": label,
                "last_checked": datetime.now().isoformat(),
                "flight": flight
            }
            send_whatsapp_alert(
                f"✈️ *تم بدء متابعة رحلة*\n"
                f"🛫 {label}\n"
                f"📅 تاريخ: {flight['date']}\n"
                f"💰 السعر الحالي: €{new_price:.2f}"
            )
        else:
            change = new_price - old_price
            change_pct = (change / old_price) * 100

            log.info(f"📊 {label}: قديم €{old_price} → جديد €{new_price} ({change_pct:+.1f}%)")

            if abs(change_pct) >= ALERT_THRESHOLD_PERCENT:
                emoji = "📉" if change < 0 else "📈"
                direction = "انخفض" if change < 0 else "ارتفع"

                message = (
                    f"{emoji} *تنبيه تغيير سعر!*\n"
                    f"✈️ {label}\n"
                    f"📅 تاريخ: {flight['date']}\n"
                    f"💰 السعر القديم: €{old_price:.2f}\n"
                    f"💰 السعر الجديد: €{new_price:.2f}\n"
                    f"📊 {direction} بـ {abs(change_pct):.1f}% (€{abs(change):.2f})\n"
                    f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M')}"
                )
                send_whatsapp_alert(message)

                saved_prices[flight_id]["price"] = new_price
                saved_prices[flight_id]["last_checked"] = datetime.now().isoformat()
            else:
                log.info(f"ℹ️ {label}: التغيير أقل من {ALERT_THRESHOLD_PERCENT}% - مش هيبعت تنبيه")
                saved_prices[flight_id]["last_checked"] = datetime.now().isoformat()

    save_prices(saved_prices)
    log.info("✅ انتهى الفحص\n")


# =============================================
#  تشغيل الجدولة كل نص ساعة
# =============================================
if __name__ == "__main__":
    log.info("🚀 تشغيل Flight Price Tracker")
    log.info(f"📱 رقم الواتساب: {WHATSAPP_PHONE}")
    log.info(f"✈️ عدد الرحلات المتابَعة: {len(FLIGHTS_TO_TRACK)}")

    # شغل أول مرة فوراً
    check_prices()

    # جدولة كل 30 دقيقة
    schedule.every(30).minutes.do(check_prices)

    log.info("⏰ الجدولة شغالة - بيفحص كل 30 دقيقة")

    while True:
        schedule.run_pending()
        time.sleep(60)
