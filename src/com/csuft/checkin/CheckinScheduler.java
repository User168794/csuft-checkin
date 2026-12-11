package com.csuft.checkin;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

import java.util.Calendar;

/**
 * 定时：打卡窗口（21:00–22:30）内多班次；幂等，已打卡的班次自动跳过。
 * v2.12：新增后台心跳（诊断链）；精确闹钟不可用时兜底升级为 setAlarmClock。
 */
final class CheckinScheduler {

    static final int WINDOW_START_MIN = 21 * 60;
    static final int WINDOW_END_MIN = 22 * 60 + 30;
    static final int[] SLOTS = {21 * 60 + 5, 21 * 60 + 35, 22 * 60 + 5, 22 * 60 + 25};
    static final int RECHECK_MIN = 22 * 60 + 35;
    private static final int RETRY_RC = 999;
    private static final int RECHECK_RC = 1000;
    private static final int HEARTBEAT_RC = 1001;
    private static final int KEEPALIVE_RC = 1002;
    private static final int EXCHANGE_RC = 1003;
    private static final int EXCHANGE_RETRY_RC = 1004;
    private static final int EXCHANGE_WATCHDOG_RC = 1005;
    static final long HEARTBEAT_INTERVAL_MS = 15 * 60 * 1000L;
    static final long KEEPALIVE_INTERVAL_MS = 60 * 60 * 1000L;
    static final long EXCHANGE_INTERVAL_MS = 2 * 60 * 60 * 1000L;

    private CheckinScheduler() {
    }

    private static PendingIntent slotPi(Context c, int slot) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("slot", slot);
        return PendingIntent.getBroadcast(c, slot, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent retryPi(Context c) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("retry", true);
        return PendingIntent.getBroadcast(c, RETRY_RC, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent recheckPi(Context c) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("recheck", true);
        return PendingIntent.getBroadcast(c, RECHECK_RC, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent heartbeatPi(Context c) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("heartbeat", true);
        return PendingIntent.getBroadcast(c, HEARTBEAT_RC, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent keepAlivePi(Context c) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("keepalive", true);
        return PendingIntent.getBroadcast(c, KEEPALIVE_RC, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent exchangePi(Context c) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("exchange", true);
        return PendingIntent.getBroadcast(c, EXCHANGE_RC, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent exchangeRetryPi(Context c) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("exchangeRetry", true);
        return PendingIntent.getBroadcast(c, EXCHANGE_RETRY_RC, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent exchangeWatchdogPi(Context c) {
        Intent i = new Intent(c, TriggerReceiver.class);
        i.setAction(TriggerReceiver.ACTION_RUN);
        i.putExtra("exchangeRetry", true);
        return PendingIntent.getBroadcast(c, EXCHANGE_WATCHDOG_RC, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    static void scheduleAll(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        // 登录会话保活/换票与自动打卡开关无关：只要还有已登录账号就维持
        if (Store.hasLoggedIn(c)) {
            armKeepAlive(c);
            ensureExchange(c);
        } else {
            cancelKeepAlive(c);
            cancelExchange(c);
        }
        if (!Store.auto(c)) {
            cancelAll(c);
            Store.setNextSlot(c, 0);
            return;
        }
        long next = Long.MAX_VALUE;
        for (int s : SLOTS) {
            long t = nextOccurrence(s);
            setExact(c, am, t, slotPi(c, s));
            if (t < next) {
                next = t;
            }
        }
        if (Store.recheck(c)) {
            long t = nextOccurrence(RECHECK_MIN);
            setExact(c, am, t, recheckPi(c));
            if (t < next) {
                next = t;
            }
        } else {
            am.cancel(recheckPi(c));
        }
        Store.setNextSlot(c, next == Long.MAX_VALUE ? 0 : next);
    }

    static void cancelAll(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        for (int s : SLOTS) {
            am.cancel(slotPi(c, s));
        }
        am.cancel(retryPi(c));
        am.cancel(recheckPi(c));
        am.cancel(heartbeatPi(c));
    }

    static void retrySoon(Context c, int seconds) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        setExact(c, am, System.currentTimeMillis() + seconds * 1000L, retryPi(c));
    }

    /** 后台心跳（诊断）：退到后台起每 15 分钟唤醒记账，直到回到前台 / 被系统清理 / 关机 */
    static void armHeartbeat(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        try {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,
                    System.currentTimeMillis() + HEARTBEAT_INTERVAL_MS, heartbeatPi(c));
        } catch (Exception ignored) {
        }
    }

    static void cancelHeartbeat(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        am.cancel(heartbeatPi(c));
    }

    /** 每 60 分钟轻触一次 CAS 登录会话，避免闲置被回收（非精确闹钟，Doze 下可能延后） */
    static void armKeepAlive(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        try {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,
                    System.currentTimeMillis() + KEEPALIVE_INTERVAL_MS, keepAlivePi(c));
        } catch (Exception ignored) {
        }
    }

    static void cancelKeepAlive(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        am.cancel(keepAlivePi(c));
    }

    /** 排定一次换票；delayMs 后触发。登录后 1 分钟先跑一次，之后每 2 小时。 */
    static void armExchange(Context c, long delayMs) {
        long at = System.currentTimeMillis() + Math.max(60_000L, delayMs);
        armExchangeAt(c, at, true);
    }

    /** 按上次成功换票时间补齐闹钟：到期就 1 分钟后跑，没到期就对到 +2 小时。 */
    static void ensureExchange(Context c) {
        if (!Store.hasLoggedIn(c)) {
            cancelExchange(c);
            return;
        }
        long now = System.currentTimeMillis();
        long next = Store.nextExchange(c);
        long at = next > now ? next : now + 60_000L;
        armExchangeAt(c, at, false);
    }

    private static void armExchangeAt(Context c, long at, boolean log) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        try {
            setExact(c, am, at, exchangePi(c));
            Store.setNextExchange(c, at);
            if (log) {
                Store.addLog(c, "换票闹钟：已排定 " + Store.fmt(at, "MM-dd HH:mm"));
            }
        } catch (Exception e) {
            Store.addLog(c, "换票闹钟：排定失败（" + e.getMessage() + "）");
        }
    }

    /** 失败账号的补换闹钟：delayMs=0 表示立即接力，不影响统一 2 小时主节奏 */
    static void armExchangeRetry(Context c, long delayMs) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        long at = System.currentTimeMillis() + Math.max(0, delayMs);
        try {
            setExact(c, am, at, exchangeRetryPi(c));
            if (delayMs > 0) {
                Store.addLog(c, "换票补换：已排定 " + Store.fmt(at, "MM-dd HH:mm"));
            }
        } catch (Exception e) {
            Store.addLog(c, "换票补换：排定失败（" + e.getMessage() + "）");
        }
    }

    /** 看门狗：正常轮次结束会取消/替换它；只有广播被系统掐掉时才由它接力 */
    static void armExchangeRetryWatchdog(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        try {
            setExact(c, am, System.currentTimeMillis() + 60_000L, exchangeWatchdogPi(c));
        } catch (Exception ignored) {
        }
    }

    static void cancelExchangeRetryWatchdog(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        am.cancel(exchangeWatchdogPi(c));
    }

    static void cancelExchange(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        if (am == null) {
            return;
        }
        am.cancel(exchangePi(c));
        am.cancel(exchangeRetryPi(c));
        am.cancel(exchangeWatchdogPi(c));
        Store.setNextExchange(c, 0);
    }

    static boolean inWindowNow() {
        Calendar n = Calendar.getInstance();
        int m = n.get(Calendar.HOUR_OF_DAY) * 60 + n.get(Calendar.MINUTE);
        return m >= WINDOW_START_MIN && m <= WINDOW_END_MIN;
    }

    private static long nextOccurrence(int slotMin) {
        Calendar c = Calendar.getInstance();
        c.set(Calendar.HOUR_OF_DAY, slotMin / 60);
        c.set(Calendar.MINUTE, slotMin % 60);
        c.set(Calendar.SECOND, 0);
        c.set(Calendar.MILLISECOND, 0);
        if (c.getTimeInMillis() <= System.currentTimeMillis()) {
            c.add(Calendar.DAY_OF_YEAR, 1);
        }
        return c.getTimeInMillis();
    }

    private static void setExact(Context c, AlarmManager am, long at, PendingIntent pi) {
        try {
            if (Build.VERSION.SDK_INT >= 31 && !am.canScheduleExactAlarms()) {
                setAlarmClock(c, am, at, pi);
            } else {
                am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi);
            }
        } catch (SecurityException e) {
            setAlarmClock(c, am, at, pi);
        }
    }

    /** 兜底（最强档）：setAlarmClock —— 免 doze / 免多数厂商省电限制；状态栏可能出现闹钟小图标 */
    private static void setAlarmClock(Context c, AlarmManager am, long at, PendingIntent pi) {
        try {
            Intent show = new Intent(c, MainActivity.class);
            PendingIntent showPi = PendingIntent.getActivity(c, 1, show,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            am.setAlarmClock(new AlarmManager.AlarmClockInfo(at, showPi), pi);
        } catch (Exception e) {
            try {
                am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi);
            } catch (Exception ignored) {
            }
        }
    }
}
