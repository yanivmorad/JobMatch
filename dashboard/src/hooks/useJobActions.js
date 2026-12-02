import { useState } from 'react';
import { taskService } from '../services/taskService';
import { useToast } from './useToast';
import { deleteAllowingNotFound, isNotFound, JOB_GONE_MESSAGE } from '../utils/apiErrors';

export const useJobActions = (onJobAdded) => {
  const toast = useToast();
  const [submitStatus, setSubmitStatus] = useState(null);
  const [duplicateJobs, setDuplicateJobs] = useState([]);

  // --- טיפול בסטטוסים (DRY) ---
  const handleActionWrapper = async (actionFn) => {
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
      console.error('❌ Error in handleActionWrapper:', e);
      
      // תמיד רענן את הרשימה גם במקרה של שגיאה
      onJobAdded();
      
      // 404: המשרה כבר לא קיימת (למשל תוכן ידני למשרה שנמחקה). הרענון למעלה מוריד אותה
      if (isNotFound(e)) {
        toast(JOB_GONE_MESSAGE, 'danger');
        setSubmitStatus(null);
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
      return false;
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
    return handleActionWrapper(async () => {
      await taskService.addManualJob(text, title, originalUrl);
      if (callback) callback();
    });
  };
  
  const handleManualUpdate = async (jobId, content, callback) => {
    return handleActionWrapper(async () => {
      await taskService.updateJobContent(jobId, content);
      if (callback) callback();
    });
  };

  // סריקה מחדש = מחיקה ואז הוספה. 404 במחיקה (המשרה כבר לא קיימת) לא עוצר את ההוספה
  const handleRescan = (url) => handleActionWrapper(async () => {
    await deleteAllowingNotFound(() => taskService.deleteJob(url));
    await taskService.addJobUrls([url]);
  });

  // ביטול = מחיקה. 404 = המשרה כבר לא קיימת, וזו הצלחה
  const handleCancel = async (url) => {
    try {
      await deleteAllowingNotFound(() => taskService.deleteJob(url));
      onJobAdded();
    } catch (err) { console.error(err); }
  };

  const handleRetry = async (url) => {
    try {
      await taskService.retryJob(url);
      onJobAdded();
    } catch (err) {
      if (isNotFound(err)) {
        // המשרה כבר לא קיימת: מרעננים כדי שתרד מהרשימה, ואומרים למה
        onJobAdded();
        toast(JOB_GONE_MESSAGE, 'danger');
      } else console.error(err);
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
