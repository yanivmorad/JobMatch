"""
רשימת חברות התחלתית למעקב, כדי שהמשתמש לא יתחיל ממסך ריק.

כל לוח נבדק חי דרך job_boards.fetch_board ב-29.12.2026 והחזיר לפחות משרה אחת בישראל. לוחות משתנים:
חברה שהחליפה מערכת גיוס תחזור עם ok=False. ממוין לפי שם. note = תחום החברה.
"""

STARTER_BOARDS = [
    {"name": "Aidoc", "url": "https://job-boards.greenhouse.io/aidocmedical", "note": "AI רפואי"},
    {"name": "AppsFlyer", "url": "https://job-boards.greenhouse.io/appsflyer", "note": "מדידת שיווק"},
    {"name": "Axonius", "url": "https://job-boards.greenhouse.io/axonius", "note": "ניהול נכסי סייבר"},
    {"name": "BioCatch", "url": "https://jobs.lever.co/biocatch", "note": "מניעת הונאות בנקאיות"},
    {"name": "Bridgewise", "url": "https://www.comeet.com/jobs/bridgewise/F9.009", "note": "AI להשקעות"},
    {"name": "Check Point", "url": "https://careers.smartrecruiters.com/CheckPointSoftwareTechnologies2", "note": "אבטחת סייבר"},
    {"name": "Cloudinary", "url": "https://jobs.lever.co/cloudinary", "note": "ניהול תמונות ווידאו"},
    {"name": "Cymulate", "url": "https://job-boards.greenhouse.io/cymulate", "note": "סימולציית תקיפות סייבר"},
    {"name": "Datarails", "url": "https://job-boards.greenhouse.io/datarails", "note": "תוכנה לכספים"},
    {"name": "DoiT", "url": "https://job-boards.greenhouse.io/doitintl", "note": "ניהול עלויות ענן"},
    {"name": "Eleos Health", "url": "https://job-boards.eu.greenhouse.io/eleoshealth", "note": "AI לבריאות הנפש"},
    {"name": "Eon", "url": "https://job-boards.eu.greenhouse.io/eonio", "note": "גיבוי ענן"},
    {"name": "Fireblocks", "url": "https://job-boards.greenhouse.io/fireblocks", "note": "תשתית לנכסים דיגיטליים"},
    {"name": "Fiverr", "url": "https://www.comeet.com/jobs/fiverr/60.002", "note": "זירת פרילנסרים"},
    {"name": "Forter", "url": "https://job-boards.greenhouse.io/forter", "note": "מניעת הונאות"},
    {"name": "Fullpath", "url": "https://www.comeet.com/jobs/fullpath/54.002", "note": "שיווק לסוכנויות רכב"},
    {"name": "Gett", "url": "https://www.comeet.com/jobs/gett/A0.002", "note": "הזמנת נסיעות"},
    {"name": "Global-e", "url": "https://www.comeet.com/jobs/global-e/62.002", "note": "מסחר אלקטרוני בינלאומי"},
    {"name": "Gong", "url": "https://job-boards.greenhouse.io/gongio", "note": "ניתוח שיחות מכירה"},
    {"name": "JFrog", "url": "https://job-boards.greenhouse.io/jfrog", "note": "כלים לפיתוח תוכנה"},
    {"name": "Lemonade", "url": "https://jobs.ashbyhq.com/lemonade", "note": "ביטוח דיגיטלי"},
    {"name": "Lusha", "url": "https://www.comeet.com/jobs/lusha/73.00B", "note": "מידע למכירות"},
    {"name": "Nexxen", "url": "https://jobs.ashbyhq.com/nexxen", "note": "טכנולוגיית פרסום"},
    {"name": "Noma Security", "url": "https://www.comeet.com/jobs/noma_security/3A.005", "note": "אבטחת AI"},
    {"name": "Optibus", "url": "https://www.comeet.com/jobs/optibus/D1.00C", "note": "תכנון תחבורה ציבורית"},
    {"name": "Overwolf", "url": "https://www.comeet.com/jobs/overwolf/B1.001", "note": "פלטפורמה לגיימינג"},
    {"name": "Pagaya", "url": "https://job-boards.greenhouse.io/pagayais", "note": "AI לאשראי"},
    {"name": "Rapyd", "url": "https://www.comeet.com/jobs/rapyd/73.00E", "note": "תשלומים בינלאומיים"},
    {"name": "Riskified", "url": "https://job-boards.greenhouse.io/riskified", "note": "מניעת הונאות מסחר"},
    {"name": "Similarweb", "url": "https://job-boards.greenhouse.io/similarweb", "note": "מודיעין דיגיטלי"},
    {"name": "Taboola", "url": "https://job-boards.greenhouse.io/taboola", "note": "פרסום והמלצות תוכן"},
    {"name": "Upwind", "url": "https://www.comeet.com/jobs/upwind/49.004", "note": "אבטחת ענן"},
    {"name": "VAST Data", "url": "https://www.comeet.com/jobs/vastdata/43.001", "note": "תשתיות נתונים"},
    {"name": "Verifone", "url": "https://job-boards.greenhouse.io/verifone", "note": "מסופי תשלום"},
    {"name": "Via", "url": "https://job-boards.greenhouse.io/via", "note": "תחבורה חכמה"},
    {"name": "Viz.ai", "url": "https://jobs.ashbyhq.com/viz.ai", "note": "AI רפואי"},
    {"name": "WalkMe", "url": "https://jobs.lever.co/walkme", "note": "הדרכה בתוך תוכנות"},
    {"name": "Wix", "url": "https://careers.smartrecruiters.com/Wix2", "note": "בניית אתרים"},
    {"name": "Wiz", "url": "https://job-boards.greenhouse.io/wizinc", "note": "אבטחת ענן"},
    {"name": "Yotpo", "url": "https://job-boards.greenhouse.io/yotpo", "note": "שיווק לחנויות אונליין"},
]
