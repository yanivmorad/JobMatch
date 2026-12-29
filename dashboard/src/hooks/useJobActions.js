import { useState } from 'react';
import { taskService } from '../services/taskService';
import { useToast } from './useToast';
import {
  deleteAllowingNotFound,
  isNotFound,
  JOB_GONE_MESSAGE,
  JOB_STILL_EXISTS_MESSAGE,
  rescanJob,
  resultAfterError,
} from '../utils/apiErrors';
import { describeError } from '../utils/errorLog';
import { manualTextErrorMessage } from '../utils/manualTextErrors';

export const useJobActions = (onJobAdded) => {
  const toast = useToast();
  const [submitStatus, setSubmitStatus] = useState(null);
  const [duplicateJobs, setDuplicateJobs] = useState([]);

  // --- טיפול בסטטוסים (DRY) ---
  // options.goneIsDone: אם המשרה כבר לא קיימת, מחזירים true ("הסתיים", למשל לסגור דיאלוג)
  const handleActionWrapper = async (actionFn, options = {}) => {
    console.log('🟢 handleActionWrapper starting...');
    setSubmitStatus('sending');
    setDuplicateJobs([]); // נקה כפילויות קודמות
    try {
      await actionFn();
      console.log('✅ Action completed successfully');
      setSubmitStatus('success');
      setTimeout(() => setSubmitStatus(null), 3000);
      onJobAdded(); // רענן את הרשימה
      return true;
    } catch (e) {
      console.error('❌ Error in handleActionWrapper:', describeError(e));
      
      // תמיד רענן את הרשימה גם במקרה של שגיאה
      onJobAdded();
      
      // שגיאה ידועה של הפעולה (למשל קישור כפול בטקסט ידני): הודעה, בלי זרימת הכפילויות
      const known = options.errorMessage?.(e);
      if (known) {
        toast(known, 'danger');
        setSubmitStatus(null);
      }
      // 404: המשרה כבר לא קיימת (למשל תוכן ידני למשרה שנמחקה). הרענון למעלה מוריד אותה
      else if (isNotFound(e)) {
        toast(JOB_GONE_MESSAGE, 'danger');
        setSubmitStatus(null);
      }
      // סריקה מחדש שלא קרתה: המשרה קיימת תחת כתובת אחרת. הכפילות חוזרת לרשימה
      else if (e.stillExists) {
        setDuplicateJobs(e.restoreDuplicates);
        setSubmitStatus(null);
        toast(JOB_STILL_EXISTS_MESSAGE, 'danger');
      }
      // בדיקה אם זו שגיאת כפילות מותאמת (מכמה לינקים)
      else if (e.isDuplicateError && e.duplicateData?.urls) {
        setDuplicateJobs(e.duplicateData.urls);
        setSubmitStatus(null);
      } 
      // שגיאת כפילות מהבקאנד (לינק בודד)
      else if (e.response?.status === 409) {
        const detail = e.response.data.detail;
        setDuplicateJobs([{
          url: detail.url,
          date: detail.date,
          company: detail.url
        }]);
        setSubmitStatus(null);
      } 
      else {
        setSubmitStatus('error');
        setTimeout(() => setSubmitStatus(null), 5000);
      }
      return resultAfterError(e, options);
    }
  };

  // טקסט גולמי -> השרת מחלץ את קישורי המשרות (services/link_extractor.py)
  const handleRawSubmit = async (rawText, callback) => {
    const result = await handleActionWrapper(async () => {
      const data = await taskService.addRawText(rawText);

      if (data.skipped_urls && data.skipped_urls.length > 0) {
        if (data.added === 0) {
          const error = new Error('All URLs were duplicates');
          error.isDuplicateError = true;
          error.duplicateData = { urls: data.skipped_urls };
          throw error;
        }
        setDuplicateJobs(data.skipped_urls);
      }
      if (callback) callback();
    });
    return result;
  };

  const handleTextSubmit = async (text, title, originalUrl = null, callback) => {
    const url = originalUrl?.trim() || null;
    return handleActionWrapper(async () => {
      await taskService.addManualJob(text, title, url);
      if (callback) callback();
    }, { errorMessage: (e) => manualTextErrorMessage(e, Boolean(url)) });
  };
  
  // תוכן ידני למשרה שנכשלה. משרה שכבר לא קיימת: אין מה לתקן, מחזירים true והדיאלוג נסגר
  const handleManualUpdate = async (jobId, content, callback) => {
    return handleActionWrapper(async () => {
      await taskService.updateJobContent(jobId, content);
      if (callback) callback();
    }, { goneIsDone: true });
  };

  // סריקה מחדש = מחיקה ואז הוספה (rescanJob). אם המשרה נשארה תחת כתובת אחרת - לא מציגים הצלחה.
  // DuplicateLinkItem מסיר את הכפילות מיד בלחיצה, לכן שומרים את הרשימה כדי להחזיר אותה
  const handleRescan = (url) => {
    const before = duplicateJobs;
    return handleActionWrapper(async () => {
      const outcome = await rescanJob(taskService, url);
      if (outcome === 'still_exists') {
        const error = new Error('Job still exists under another URL');
        error.stillExists = true;
        error.restoreDuplicates = before;
        throw error;
      }
    });
  };

  // ביטול = מחיקה. 404 = המשרה כבר לא קיימת, וזו הצלחה
  const handleCancel = async (url) => {
    try {
      await deleteAllowingNotFound(() => taskService.deleteJob(url));
      onJobAdded();
    } catch (err) { console.error(describeError(err)); }
  };

  // מחזיר true רק אם הבקשה התקבלה
  const handleRetry = async (url) => {
    try {
      await taskService.retryJob(url);
      onJobAdded();
      return true;
    } catch (err) {
      if (isNotFound(err)) {
        // המשרה כבר לא קיימת: מרעננים כדי שתרד מהרשימה, ואומרים למה
        onJobAdded();
        toast(JOB_GONE_MESSAGE, 'danger');
      } else console.error(describeError(err));
      return false;
    }
  };

  const handleDismissDuplicate = (url) => {
    setDuplicateJobs(prev => prev.filter(job => job.url !== url));
  };

  return {
    submitStatus,
    duplicateJobs,
    setDuplicateJobs,
    handleRawSubmit,
    handleTextSubmit,
    handleManualUpdate,
    handleRescan,
    handleCancel,
    handleRetry,
    handleDismissDuplicate
  };
};
