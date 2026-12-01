# trial-reels – סוכן שמעלה 7 רילסים ותיקים ביום כטרייל רילס

רץ על GitHub Actions. אין שרת ואין מחשב שצריך להיות דלוק.

| מה | איפה |
|---|---|
| הסוכן | `agent.yml` – בשעות 10:03, 14:03, 18:03 (שעון ישראל) |
| השומר | `guard.yml` – בשעות 11:33, 15:33, 19:33 |
| הניטור | `monitor.yml` – כל ערב. הרישום ב-`monitoring/agents.json` |
| מבחן המסלול המלא | `e2e.yml` – בכל פריסה, וגם מהשומר ביום שקט |
| הגדרה ראשונית / החלפת טוקן | `bootstrap.yml` (הרצה ידנית) |
| הוצאת ריל מהסבב | `exclude.yml` (הרצה ידנית, לפי קוד הריל) |
| מצב, קטלוג, נעילה, טוקן מוצפן, התראות | ענף `state` |
| אחסון ציבורי לסרטונים | GitHub Pages (מתרוקן בסוף כל הרצה) |

## התקנה (פעם אחת)
1. ליצור מאגר **ציבורי** בשם `trial-reels` ולדחוף אליו את הקוד. המאגר ציבורי כי GitHub Pages בחינם עובד רק ככה. אין בקוד שום סוד.
2. Settings → Pages → Source: **GitHub Actions**.
3. Settings → Secrets and variables → Actions, להוסיף:
   - `META_APP_ID`, `META_APP_SECRET`
   - `META_SHORT_TOKEN`: טוקן משתמש מ-Graph API Explorer עם ההרשאות
     `instagram_basic, instagram_content_publish, instagram_manage_insights, pages_show_list, pages_read_engagement, business_management`
   - לא חובה: `ALERT_EMAIL_TO`, `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`. גם בלעדיהם כל התראה נפתחת כ-Issue במאגר, ו-GitHub שולח עליה מייל.
4. Actions → bootstrap → Run workflow. צריך להריץ אותו תוך שעה מיצירת הטוקן הקצר.
   ההרצה בונה טוקן עמוד שלא פג, את הקטלוג מיוני 2025 ואת המצב הראשוני.
5. Actions → e2e → Run workflow. זה המסלול המלא עד שורה אחת לפני הפרסום.

אם תחליף סיסמה בפייסבוק: טוקן קצר חדש ב-`META_SHORT_TOKEN`, ואז להריץ שוב את bootstrap. ההרצה מחליפה רק את הטוקן, והמצב לא נגרע.
