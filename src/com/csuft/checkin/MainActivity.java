package com.csuft.checkin;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.InputType;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.CompoundButton;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** 多账号主界面：账号列表、按顺序打卡/复核、2 小时统一换票。 */
public class MainActivity extends Activity {

    private static final int REQ_EXPORT = 2001;
    private static final int REQ_IMPORT = 2002;
    private static final int MAX_ACCOUNTS = 20;

    private TextView tvStatus, tvStatusSub, tvAutoTag, tvAuth, tvRecords, tvNext, tvLogPreview;
    private Button btnCheckin, btnRefresh, btnAuth, btnLog;
    private Switch swAuto, swRecheck;
    private boolean firstStart = true;
    private String pendingBackupPassword = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Store.migrate(this);
        setContentView(R.layout.activity_main);

        tvStatus = (TextView) findViewById(R.id.tvStatus);
        tvStatusSub = (TextView) findViewById(R.id.tvStatusSub);
        tvAutoTag = (TextView) findViewById(R.id.tvAutoTag);
        tvAuth = (TextView) findViewById(R.id.tvAuth);
        tvRecords = (TextView) findViewById(R.id.tvRecords);
        tvNext = (TextView) findViewById(R.id.tvNext);
        tvLogPreview = (TextView) findViewById(R.id.tvLogPreview);
        btnCheckin = (Button) findViewById(R.id.btnCheckin);
        btnRefresh = (Button) findViewById(R.id.btnRefresh);
        btnAuth = (Button) findViewById(R.id.btnAuth);
        btnLog = (Button) findViewById(R.id.btnLog);
        swAuto = (Switch) findViewById(R.id.swAuto);
        swRecheck = (Switch) findViewById(R.id.swRecheck);

        btnAuth.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showAccountManager();
            }
        });
        btnCheckin.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                runManual();
            }
        });
        btnRefresh.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                refreshUi();
                queryStatusAsync();
            }
        });
        btnLog.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showLogDialog();
            }
        });
        swAuto.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton b, boolean checked) {
                Store.setAuto(MainActivity.this, checked);
                CheckinScheduler.scheduleAll(MainActivity.this);
                tvAutoTag.setText("自动：" + (checked ? "开" : "关"));
                Store.addLog(MainActivity.this, "自动开关 → " + (checked ? "开" : "关"));
                Toast.makeText(MainActivity.this,
                        checked ? "已开启每日自动打卡（21:00–22:30 复核）" : "已关闭自动打卡",
                        Toast.LENGTH_SHORT).show();
            }
        });
        swRecheck.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton b, boolean checked) {
                Store.setRecheck(MainActivity.this, checked);
                CheckinScheduler.scheduleAll(MainActivity.this);
                Store.addLog(MainActivity.this, "复核开关 → " + (checked ? "开" : "关"));
                Toast.makeText(MainActivity.this,
                        checked ? "已开启复核（22:35 通知最终判词）" : "已关闭复核",
                        Toast.LENGTH_SHORT).show();
            }
        });
        ((Button) findViewById(R.id.btnBattery)).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                applyBatteryWhitelist();
            }
        });

        Store.addLog(this, "打开 App");
        Notify.ensure(this);
        requestNotifPermission();
    }

    @Override
    protected void onStart() {
        super.onStart();
        CheckinScheduler.cancelHeartbeat(this);
        if (!firstStart) {
            Store.addLog(this, "前台恢复");
        }
        firstStart = false;
    }

    @Override
    protected void onResume() {
        super.onResume();
        Store.migrate(this);
        CheckinScheduler.scheduleAll(this);
        refreshUi();
        queryStatusAsync();
    }

    @Override
    protected void onStop() {
        super.onStop();
        Store.addLog(this, "退到后台");
        CheckinScheduler.armHeartbeat(this);
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (isFinishing()) {
            Store.addLog(this, "关闭 App");
            Notify.closed(this);
        }
    }

    // ---------- 手动打卡：按列表顺序 1..N ----------
    private void runManual() {
        if (!Store.hasAccounts(this)) {
            Toast.makeText(this, "还没有账号，先添加一个", Toast.LENGTH_LONG).show();
            showLoginDialog(null, null);
            return;
        }
        if (!Store.hasLoggedIn(this)) {
            Toast.makeText(this, "还没有已登录账号，请先登录", Toast.LENGTH_LONG).show();
            showAccountManager();
            return;
        }
        btnCheckin.setEnabled(false);
        tvStatus.setText("打卡中…");
        tvStatusSub.setText("按账号 1、2、3… 顺序执行");
        new Thread(new Runnable() {
            @Override
            public void run() {
                JSONArray arr = Store.accounts(MainActivity.this);
                StringBuilder sb = new StringBuilder();
                boolean anyFail = false;
                boolean loginIssue = false;
                int enabled = 0;
                synchronized (Store.ACCOUNT_LOCK) {
                    String prev = Store.activePhone(MainActivity.this);
                    for (int i = 0; i < arr.length(); i++) {
                        final String phone = arr.optString(i);
                        final String tag = String.valueOf(i + 1) + "号";
                        if (!Store.enabled(MainActivity.this, phone)) {
                            append(sb, tag + " 已停用");
                            continue;
                        }
                        Store.setActive(MainActivity.this, phone);
                        if (!phone.equals(Store.activePhone(MainActivity.this))) {
                            append(sb, tag + " 账号已变更");
                            continue;
                        }
                        enabled++;
                        if (!Store.isLoggedIn(MainActivity.this)) {
                            append(sb, tag + " 未登录");
                            loginIssue = true;
                            continue;
                        }
                        runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                tvStatusSub.setText(tag + " 打卡中…");
                            }
                        });
                        try {
                            String token = Auth.getValidToken(MainActivity.this);
                            CheckinCore.Res res = CheckinCore.runOnce(token, true,
                                    new CheckinCore.Log() {
                                        @Override
                                        public void line(final String action, final String result) {
                                            runOnUiThread(new Runnable() {
                                                @Override
                                                public void run() {
                                                    tvStatusSub.setText(tag + " " + action + "：" + result);
                                                }
                                            });
                                        }
                                    });
                            append(sb, tag + " " + res.msg);
                            if (!res.ok) {
                                anyFail = true;
                            }
                        } catch (Auth.NeedLogin e) {
                            append(sb, tag + " 登录失效");
                            loginIssue = true;
                        } catch (Exception e) {
                            append(sb, tag + " 执行异常：" + e.getMessage());
                            anyFail = true;
                        }
                    }
                    if (!prev.isEmpty()) {
                        Store.setActive(MainActivity.this, prev);
                    }
                }
                if (enabled == 0) {
                    append(sb, "没有启用的账号");
                }
                final String msg = sb.toString();
                final boolean ok = enabled > 0 && !anyFail && !loginIssue;
                final boolean fLoginIssue = loginIssue;
                Store.setLast(MainActivity.this, ok, msg);
                Store.addRecord(MainActivity.this, ok, msg);
                Store.addLog(MainActivity.this, "手动打卡：" + msg);
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        btnCheckin.setEnabled(true);
                        tvStatus.setText(ok ? "全部完成" : "部分未完成");
                        tvStatus.setTextColor(getResources().getColor(
                                ok ? R.color.ok : R.color.danger));
                        tvStatusSub.setText(msg);
                        refreshUi();
                        Toast.makeText(MainActivity.this, msg, Toast.LENGTH_LONG).show();
                        if (fLoginIssue) {
                            Toast.makeText(MainActivity.this,
                                    "有账号登录失效，请到「管理账号」重新登录",
                                    Toast.LENGTH_LONG).show();
                        }
                    }
                });
            }
        }).start();
    }

    // ---------- 状态查询：按列表顺序 1..N ----------
    private void queryStatusAsync() {
        if (!Store.hasAccounts(this)) {
            tvStatus.setText("还没有账号");
            tvStatus.setTextColor(getResources().getColor(R.color.accent));
            tvStatusSub.setText("点「管理账号」添加账号，登录一次即可");
            return;
        }
        if (!Store.hasLoggedIn(this)) {
            tvStatus.setText("账号未登录");
            tvStatus.setTextColor(getResources().getColor(R.color.accent));
            tvStatusSub.setText("打开「管理账号」完成登录");
            return;
        }
        if (btnRefresh != null) {
            btnRefresh.setEnabled(false);
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                JSONArray arr = Store.accounts(MainActivity.this);
                StringBuilder sb = new StringBuilder();
                boolean anyIssue = false;
                boolean anyUnsigned = false;
                int enabled = 0;
                synchronized (Store.ACCOUNT_LOCK) {
                    String prev = Store.activePhone(MainActivity.this);
                    for (int i = 0; i < arr.length(); i++) {
                        String phone = arr.optString(i);
                        String tag = String.valueOf(i + 1) + "号";
                        if (!Store.enabled(MainActivity.this, phone)) {
                            append(sb, tag + " 已停用");
                            continue;
                        }
                        Store.setActive(MainActivity.this, phone);
                        if (!phone.equals(Store.activePhone(MainActivity.this))) {
                            append(sb, tag + " 账号已变更");
                            anyIssue = true;
                            continue;
                        }
                        enabled++;
                        if (!Store.isLoggedIn(MainActivity.this)) {
                            append(sb, tag + " 未登录");
                            anyIssue = true;
                            continue;
                        }
                        try {
                            CheckinCore.Res r = CheckinCore.queryStatus(
                                    Auth.getValidToken(MainActivity.this));
                            if (r.ok) {
                                append(sb, tag + " 已打卡"
                                        + (r.signTime.isEmpty() ? "" : "（" + r.signTime + "）"));
                            } else if (r.msg.startsWith("查询失败")) {
                                append(sb, tag + " 查询失败："
                                        + r.msg.substring("查询失败：".length()));
                                anyIssue = true;
                            } else {
                                append(sb, tag + " 未打卡");
                                anyUnsigned = true;
                            }
                        } catch (Auth.NeedLogin e) {
                            append(sb, tag + " 登录失效");
                            anyIssue = true;
                        } catch (Exception e) {
                            append(sb, tag + " 查询异常：" + e.getMessage());
                            anyIssue = true;
                        }
                    }
                    if (!prev.isEmpty()) {
                        Store.setActive(MainActivity.this, prev);
                    }
                }
                if (enabled == 0) {
                    append(sb, "没有启用的账号");
                }
                final String msg = sb.toString();
                final boolean issue = anyIssue;
                final boolean unsigned = anyUnsigned;
                final boolean none = enabled == 0;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        if (btnRefresh != null) {
                            btnRefresh.setEnabled(true);
                        }
                        if (none) {
                            tvStatus.setText("没有启用的账号");
                            tvStatus.setTextColor(getResources().getColor(R.color.muted));
                        } else if (issue) {
                            tvStatus.setText("部分账号需处理");
                            tvStatus.setTextColor(getResources().getColor(R.color.danger));
                        } else if (unsigned) {
                            tvStatus.setText("部分未打卡");
                            tvStatus.setTextColor(getResources().getColor(R.color.accent));
                        } else {
                            tvStatus.setText("全部已打卡");
                            tvStatus.setTextColor(getResources().getColor(R.color.ok));
                        }
                        tvStatusSub.setText(msg + "\n自动班次：21:05 / 21:35 / 22:05 / 22:25");
                    }
                });
            }
        }).start();
    }

    private void refreshUi() {
        boolean auto = Store.auto(this);
        if (swAuto.isChecked() != auto) {
            swAuto.setChecked(auto);
        }
        tvAutoTag.setText("自动：" + (auto ? "开" : "关"));
        if (swRecheck.isChecked() != Store.recheck(this)) {
            swRecheck.setChecked(Store.recheck(this));
        }

        int total = Store.accountCount(this);
        if (total == 0) {
            tvAuth.setText("还没有打卡账号\n点右侧「管理账号」添加");
            tvAuth.setTextColor(getResources().getColor(R.color.muted));
            btnAuth.setText("管理账号");
        } else {
            int logged = 0;
            int enabled = 0;
            long latest = 0;
            long minExpMs = Long.MAX_VALUE;
            StringBuilder pending = new StringBuilder();
            StringBuilder dead = new StringBuilder();
            JSONArray arr = Store.accounts(this);
            for (int i = 0; i < arr.length(); i++) {
                String phone = arr.optString(i);
                if (Store.isLoggedIn(this, phone)) {
                    logged++;
                    if (Store.enabled(this, phone)) {
                        long expSec = Store.refreshExp(this, phone);
                        if (expSec > 0 && expSec * 1000L < minExpMs) {
                            minExpMs = expSec * 1000L;
                        }
                    }
                }
                if (Store.enabled(this, phone)) {
                    enabled++;
                }
                latest = Math.max(latest, Store.lastRenewOk(this, phone));
                if (Store.exchangeFail(this, phone)) {
                    if (pending.length() > 0) {
                        pending.append("、");
                    }
                    pending.append(i + 1).append("号");
                }
                if (Store.isLoggedIn(this, phone) && Store.tgcDead(this, phone)) {
                    if (dead.length() > 0) {
                        dead.append("、");
                    }
                    dead.append(i + 1).append("号");
                }
            }
            long next = Store.nextExchange(this);
            String lastText = latest > 0 ? Store.fmt(latest, "MM-dd HH:mm") : "未执行";
            String nextText;
            if (next <= 0) {
                nextText = "待排定";
            } else if (next < System.currentTimeMillis()) {
                nextText = "待重排";
            } else {
                nextText = Store.fmt(next, "MM-dd HH:mm");
            }
            tvAuth.setText("账号 " + total + " 个 · 已登录 " + logged + " · 启用 " + enabled
                    + "\n上次换票 " + lastText + " · 下次 " + nextText
                    + (minExpMs < Long.MAX_VALUE ? "\n打卡令牌最短有效至 " + Store.fmt(minExpMs, "MM-dd HH:mm") : "")
                    + (pending.length() > 0 ? "\n换票待补换：" + pending : "")
                    + (dead.length() > 0 ? "\n会话已失效（请重登）：" + dead : ""));
            tvAuth.setTextColor(getResources().getColor(
                    logged > 0 ? R.color.muted : R.color.accent));
            btnAuth.setText("管理账号");
        }

        long nx = Store.nextSlot(this);
        tvNext.setText(nx > 0
                ? "下次自动班次：" + Store.fmt(nx, "MM-dd HH:mm")
                : "下次自动班次：未排定（请检查自动开关）");
        JSONArray lg = Store.logs(this);
        StringBuilder lb = new StringBuilder();
        for (int i = 0; i < lg.length() && i < 3; i++) {
            JSONObject lo = lg.optJSONObject(i);
            if (lo == null) {
                continue;
            }
            if (lb.length() > 0) {
                lb.append("\n");
            }
            lb.append(Store.fmt(lo.optLong("ts"), "MM-dd HH:mm:ss")).append("  ")
                    .append(lo.optString("t"));
        }
        tvLogPreview.setText(lb.length() == 0 ? getString(R.string.log_empty) : lb.toString());

        JSONArray arr = Store.records(this);
        if (arr.length() == 0) {
            tvRecords.setText(R.string.records_empty);
            return;
        }
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < arr.length(); i++) {
            JSONObject o = arr.optJSONObject(i);
            if (o == null) {
                continue;
            }
            if (sb.length() > 0) {
                sb.append("\n");
            }
            sb.append(Store.fmt(o.optLong("ts"), "MM-dd HH:mm")).append("  ")
                    .append(o.optBoolean("ok") ? "✅ " : "⚠️ ")
                    .append(o.optString("msg"));
        }
        tvRecords.setText(sb.toString());
    }

    // ---------- 账号管理 ----------
    private void showAccountManager() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(16), dp(8), dp(16), 0);

        TextView hint = new TextView(this);
        hint.setTextSize(12);
        hint.setTextColor(getResources().getColor(R.color.muted));
        hint.setText("按列表顺序 1、2、3… 打卡和复核；点击账号可编辑。");
        root.addView(hint);

        ScrollView sv = new ScrollView(this);
        LinearLayout.LayoutParams svLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(380));
        sv.setLayoutParams(svLp);
        final LinearLayout list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        sv.addView(list);
        root.addView(sv);

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.HORIZONTAL);
        actions.setPadding(0, dp(8), 0, 0);
        Button add = smallButton("添加账号");
        Button imp = smallButton("导入备份");
        Button exp = smallButton("导出备份");
        actions.addView(add, weightParams());
        actions.addView(imp, weightParams());
        actions.addView(exp, weightParams());
        root.addView(actions);

        final AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle("打卡账号（按顺序执行）")
                .setView(root)
                .setNegativeButton("关闭", null)
                .create();

        final Runnable[] rebuildRef = new Runnable[1];
        rebuildRef[0] = new Runnable() {
            @Override
            public void run() {
                list.removeAllViews();
                JSONArray arr = Store.accounts(MainActivity.this);
                if (arr.length() == 0) {
                    TextView empty = new TextView(MainActivity.this);
                    empty.setText("还没有账号。点下方「添加账号」登录一个。");
                    empty.setTextSize(13);
                    empty.setPadding(dp(8), dp(16), dp(8), dp(16));
                    empty.setTextColor(getResources().getColor(R.color.muted));
                    list.addView(empty);
                    return;
                }
                for (int i = 0; i < arr.length(); i++) {
                    final String phone = arr.optString(i);
                    TextView row = new TextView(MainActivity.this);
                    row.setTextSize(14);
                    row.setPadding(dp(8), dp(12), dp(8), dp(12));
                    String status = Store.isLoggedIn(MainActivity.this, phone) ? "已登录" : "未登录";
                    status += Store.enabled(MainActivity.this, phone) ? " · 启用" : " · 停用";
                    String note = Store.note(MainActivity.this, phone);
                    if (!note.isEmpty()) {
                        status += " · " + note;
                    }
                    long exch = Store.lastRenewOk(MainActivity.this, phone);
                    status += exch > 0 ? " · 换票 " + Store.fmt(exch, "MM-dd HH:mm")
                            : " · 未换票";
                    long expSec = Store.refreshExp(MainActivity.this, phone);
                    if (Store.isLoggedIn(MainActivity.this, phone) && expSec > 0) {
                        status += " · 令牌至 " + Store.fmt(expSec * 1000L, "MM-dd HH:mm");
                    }
                    if (Store.exchangeFail(MainActivity.this, phone)) {
                        status += " · 待补换";
                    }
                    if (Store.isLoggedIn(MainActivity.this, phone) && Store.tgcDead(MainActivity.this, phone)) {
                        status += " · 会话已失效（请重登）";
                    }
                    row.setText((i + 1) + ". " + maskPhone(phone) + "\n" + status);
                    row.setOnClickListener(new View.OnClickListener() {
                        @Override
                        public void onClick(View v) {
                            showAccountEditor(phone, rebuildRef[0]);
                        }
                    });
                    list.addView(row);
                    View line = new View(MainActivity.this);
                    line.setBackgroundColor(0xFFE7DDCC);
                    line.setLayoutParams(new LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT, 1));
                    list.addView(line);
                }
            }
        };
        final Runnable rebuild = rebuildRef[0];

        add.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showLoginDialog(null, rebuild);
            }
        });
        imp.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                dlg.dismiss();
                promptBackup(false);
            }
        });
        exp.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                dlg.dismiss();
                promptBackup(true);
            }
        });

        rebuild.run();
        dlg.show();
    }

    private void showAccountEditor(final String phone, final Runnable refreshList) {
        LinearLayout lay = new LinearLayout(this);
        lay.setOrientation(LinearLayout.VERTICAL);
        lay.setPadding(dp(18), dp(8), dp(18), 0);

        TextView phoneView = new TextView(this);
        phoneView.setTextSize(14);
        phoneView.setText("手机号：" + maskPhone(phone) + "（不可修改）");
        lay.addView(phoneView);

        final EditText note = new EditText(this);
        note.setHint("备注（可选）");
        note.setText(Store.note(this, phone));
        lay.addView(note);

        final CheckBox enabled = new CheckBox(this);
        enabled.setText("启用此账号（参与按顺序打卡）");
        enabled.setChecked(Store.enabled(this, phone));
        lay.addView(enabled);

        LinearLayout ops = new LinearLayout(this);
        ops.setOrientation(LinearLayout.HORIZONTAL);
        ops.setPadding(0, dp(8), 0, 0);
        Button up = smallButton("上移");
        Button down = smallButton("下移");
        Button relogin = smallButton("重新登录");
        Button del = smallButton("删除");
        ops.addView(up, weightParams());
        ops.addView(down, weightParams());
        ops.addView(relogin, weightParams());
        ops.addView(del, weightParams());
        lay.addView(ops);

        final AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle("编辑账号")
                .setView(lay)
                .setPositiveButton("保存", null)
                .setNegativeButton("取消", null)
                .create();

        dlg.setOnShowListener(new DialogInterface.OnShowListener() {
            @Override
            public void onShow(DialogInterface di) {
                dlg.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(
                        new View.OnClickListener() {
                            @Override
                            public void onClick(View v) {
                                Store.setNote(MainActivity.this, phone, note.getText().toString().trim());
                                Store.setEnabled(MainActivity.this, phone, enabled.isChecked());
                                dlg.dismiss();
                                refreshList.run();
                                refreshUi();
                                CheckinScheduler.scheduleAll(MainActivity.this);
                            }
                        });
            }
        });

        up.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Store.moveAccount(MainActivity.this, phone, -1);
                dlg.dismiss();
                refreshList.run();
                refreshUi();
            }
        });
        down.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Store.moveAccount(MainActivity.this, phone, 1);
                dlg.dismiss();
                refreshList.run();
                refreshUi();
            }
        });
        relogin.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                dlg.dismiss();
                showLoginDialog(phone, refreshList);
            }
        });
        del.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("删除账号")
                        .setMessage("删除 " + maskPhone(phone) + " 的登录令牌和会话？")
                        .setPositiveButton("删除", new DialogInterface.OnClickListener() {
                            @Override
                            public void onClick(DialogInterface d, int which) {
                                Store.removeAccount(MainActivity.this, phone);
                                dlg.dismiss();
                                refreshList.run();
                                refreshUi();
                                queryStatusAsync();
                                CheckinScheduler.scheduleAll(MainActivity.this);
                                Store.addLog(MainActivity.this, "账号：已删除一个账号");
                            }
                        })
                        .setNegativeButton("取消", null)
                        .show();
            }
        });
        dlg.show();
    }

    private Button smallButton(String text) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setPadding(dp(6), dp(4), dp(6), dp(4));
        return b;
    }

    private LinearLayout.LayoutParams weightParams() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0,
                LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        lp.setMargins(dp(2), 0, dp(2), 0);
        return lp;
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    // ---------- 登录（添加账号 / 重新登录） ----------
    private void showLoginDialog(final String prefillPhone, final Runnable onSuccess) {
        LinearLayout lay = new LinearLayout(this);
        lay.setOrientation(LinearLayout.VERTICAL);
        float d = getResources().getDisplayMetrics().density;
        lay.setPadding((int) (18 * d), (int) (8 * d), (int) (18 * d), 0);

        final EditText etPhone = new EditText(this);
        etPhone.setHint("手机号（统一认证绑定的号码）");
        etPhone.setInputType(InputType.TYPE_CLASS_PHONE);
        etPhone.setText(prefillPhone == null ? "" : prefillPhone);
        if (prefillPhone != null) {
            etPhone.setEnabled(false);
        }

        final Button btnSend = new Button(this);
        btnSend.setAllCaps(false);
        btnSend.setText("发送验证码");

        final EditText etCode = new EditText(this);
        etCode.setHint("短信验证码");
        etCode.setInputType(InputType.TYPE_CLASS_NUMBER);

        TextView tvHint = new TextView(this);
        tvHint.setTextSize(12);
        tvHint.setTextColor(getResources().getColor(R.color.muted));
        tvHint.setText(prefillPhone == null
                ? "每个账号只需登录一次（持久会话约 7 天，配合每 2 小时自动换票可顺延至约 14 天；失效时会提醒重登）。"
                : "该账号手机号不可修改；重新登录后恢复 7 天持久会话并参加每 2 小时统一换票。");

        lay.addView(etPhone);
        lay.addView(btnSend);
        lay.addView(etCode);
        lay.addView(tvHint);

        final AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle(prefillPhone == null ? "添加打卡账号" : "重新登录账号")
                .setView(lay)
                .setPositiveButton("登录", null)
                .setNegativeButton("取消", null)
                .create();

        btnSend.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                final String phone = etPhone.getText().toString().trim();
                if (phone.length() < 11) {
                    Toast.makeText(MainActivity.this, "请输入 11 位手机号", Toast.LENGTH_SHORT).show();
                    return;
                }
                if (prefillPhone == null && !Store.hasAccount(MainActivity.this, phone)
                        && Store.accountCount(MainActivity.this) >= MAX_ACCOUNTS) {
                    Toast.makeText(MainActivity.this, "账号数量已达上限 20 个",
                            Toast.LENGTH_LONG).show();
                    return;
                }
                btnSend.setEnabled(false);
                btnSend.setText("发送中…");
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        String err = null;
                        try {
                            Auth.loginSendSms(phone);
                        } catch (Exception e) {
                            err = e.getMessage();
                        }
                        final String fErr = err;
                        runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                if (fErr == null) {
                                    btnSend.setText("重新发送(60s)");
                                    Toast.makeText(MainActivity.this,
                                            "验证码已发送，请查收短信（可能有延迟）",
                                            Toast.LENGTH_LONG).show();
                                    btnSend.postDelayed(new Runnable() {
                                        @Override
                                        public void run() {
                                            btnSend.setEnabled(true);
                                            btnSend.setText("重新发送");
                                        }
                                    }, 60000);
                                } else {
                                    btnSend.setEnabled(true);
                                    btnSend.setText("发送验证码");
                                    Store.addRecord(MainActivity.this, false, "发送失败：" + fErr);
                                    Store.addLog(MainActivity.this, "发送验证码失败：" + fErr);
                                    refreshUi();
                                    Toast.makeText(MainActivity.this,
                                            "发送失败：" + fErr, Toast.LENGTH_LONG).show();
                                }
                            }
                        });
                    }
                }).start();
            }
        });

        dlg.setOnShowListener(new DialogInterface.OnShowListener() {
            @Override
            public void onShow(DialogInterface di) {
                dlg.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(
                        new View.OnClickListener() {
                            @Override
                            public void onClick(View v) {
                                final String phone = etPhone.getText().toString().trim();
                                final String code = etCode.getText().toString().trim();
                                if (phone.length() < 11 || code.isEmpty()) {
                                    Toast.makeText(MainActivity.this, "请填写手机号和验证码",
                                            Toast.LENGTH_SHORT).show();
                                    return;
                                }
                                final Button ok = dlg.getButton(AlertDialog.BUTTON_POSITIVE);
                                ok.setEnabled(false);
                                ok.setText("登录中…");
                                new Thread(new Runnable() {
                                    @Override
                                    public void run() {
                                        String err = null;
                                        try {
                                            Auth.loginWithSms(MainActivity.this, phone, code);
                                        } catch (Exception e) {
                                            err = e.getMessage();
                                        }
                                        final String fErr = err;
                                        runOnUiThread(new Runnable() {
                                            @Override
                                            public void run() {
                                                if (fErr == null) {
                                                    dlg.dismiss();
                                                    Store.addLog(MainActivity.this,
                                                            "登录成功（" + maskPhone(phone) + "），账号已加入列表");
                                                    if (Store.nextExchange(MainActivity.this) <= 0) {
                                                        CheckinScheduler.armExchange(MainActivity.this,
                                                                CheckinScheduler.EXCHANGE_INTERVAL_MS);
                                                    }
                                                    CheckinScheduler.scheduleAll(MainActivity.this);
                                                    refreshUi();
                                                    queryStatusAsync();
                                                    if (onSuccess != null) {
                                                        onSuccess.run();
                                                    }
                                                    Toast.makeText(MainActivity.this,
                                                            "登录成功，账号已加入列表（2 小时统一换票）",
                                                            Toast.LENGTH_LONG).show();
                                                } else {
                                                    ok.setEnabled(true);
                                                    ok.setText("登录");
                                                    Store.addRecord(MainActivity.this, false,
                                                            "登录失败：" + fErr);
                                                    Store.addLog(MainActivity.this, "登录失败：" + fErr);
                                                    refreshUi();
                                                    new AlertDialog.Builder(MainActivity.this)
                                                            .setTitle("登录失败")
                                                            .setMessage(fErr)
                                                            .setPositiveButton("知道了", null)
                                                            .show();
                                                }
                                            }
                                        });
                                    }
                                }).start();
                            }
                        });
            }
        });
        dlg.show();
    }

    // ---------- 加密备份导入/导出 ----------
    private void promptBackup(final boolean export) {
        final EditText pw = new EditText(this);
        pw.setHint("备份密码（至少 4 位）");
        pw.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        new AlertDialog.Builder(this)
                .setTitle(export ? "导出账号备份" : "导入账号备份")
                .setMessage("备份包含所有账号的登录令牌与会话，必须用密码加密。\n请设置一个密码并妥善保管。")
                .setView(pw)
                .setPositiveButton("继续", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface d, int which) {
                        String p = pw.getText().toString();
                        if (p.length() < 4) {
                            Toast.makeText(MainActivity.this, "密码至少 4 位",
                                    Toast.LENGTH_LONG).show();
                            return;
                        }
                        pendingBackupPassword = p;
                        if (export) {
                            Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT);
                            i.addCategory(Intent.CATEGORY_OPENABLE);
                            i.setType("application/octet-stream");
                            i.putExtra(Intent.EXTRA_TITLE, "平安打卡备份-"
                                    + new SimpleDateFormat("yyyyMMdd-HHmm", Locale.US)
                                    .format(new Date()) + ".csbak");
                            startActivityForResult(i, REQ_EXPORT);
                        } else {
                            Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                            i.addCategory(Intent.CATEGORY_OPENABLE);
                            i.setType("*/*");
                            startActivityForResult(i, REQ_IMPORT);
                        }
                    }
                })
                .setNegativeButton("取消", null)
                .show();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (resultCode != RESULT_OK || data == null || data.getData() == null) {
            pendingBackupPassword = "";
            return;
        }
        final Uri uri = data.getData();
        final boolean export = requestCode == REQ_EXPORT;
        if (requestCode != REQ_EXPORT && requestCode != REQ_IMPORT) {
            return;
        }
        final String password = pendingBackupPassword;
        pendingBackupPassword = "";
        new Thread(new Runnable() {
            @Override
            public void run() {
                String msg;
                boolean ok = true;
                int imported = 0;
                try {
                    if (export) {
                        String plain = Backup.exportJson(MainActivity.this);
                        String sealed = Backup.seal(plain, password);
                        writeUri(uri, sealed);
                        msg = "已导出 " + Store.accountCount(MainActivity.this) + " 个账号。";
                    } else {
                        String envelope = readUri(uri);
                        String plain = Backup.open(envelope, password);
                        imported = Backup.importJson(MainActivity.this, plain);
                        msg = "已导入 " + imported + " 个账号；同号账号已用备份覆盖。";
                    }
                } catch (Exception e) {
                    ok = false;
                    msg = "失败：" + e.getMessage();
                }
                final String fMsg = msg;
                final boolean fOk = ok;
                final int fImported = imported;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        new AlertDialog.Builder(MainActivity.this)
                                .setTitle(fOk ? (export ? "备份完成" : "导入完成") : "操作失败")
                                .setMessage(fMsg)
                                .setPositiveButton("知道了", null)
                                .show();
                        refreshUi();
                        if (!export && fOk) {
                            CheckinScheduler.scheduleAll(MainActivity.this);
                            CheckinScheduler.armExchange(MainActivity.this, 60_000L);
                            queryStatusAsync();
                        }
                    }
                });
            }
        }).start();
    }

    private String readUri(Uri uri) throws Exception {
        InputStream in = getContentResolver().openInputStream(uri);
        if (in == null) {
            throw new Exception("无法读取文件");
        }
        try {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            int total = 0;
            while ((n = in.read(buf)) > 0) {
                total += n;
                if (total > 5_000_000) {
                    throw new Exception("备份文件过大（超过 5MB）");
                }
                bos.write(buf, 0, n);
            }
            return new String(bos.toByteArray(), "UTF-8");
        } finally {
            in.close();
        }
    }

    private void writeUri(Uri uri, String text) throws Exception {
        OutputStream out = getContentResolver().openOutputStream(uri);
        if (out == null) {
            throw new Exception("无法写入文件");
        }
        try {
            out.write(text.getBytes("UTF-8"));
            out.flush();
        } finally {
            out.close();
        }
    }

    // ---------- 运行日志 ----------
    private void showLogDialog() {
        JSONArray arr = Store.logs(this);
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < arr.length(); i++) {
            JSONObject o = arr.optJSONObject(i);
            if (o == null) {
                continue;
            }
            sb.append(Store.fmt(o.optLong("ts"), "MM-dd HH:mm:ss")).append("  ")
                    .append(o.optString("t")).append("\n");
        }
        if (sb.length() == 0) {
            sb.append(getString(R.string.log_empty));
        }
        ScrollView sv = new ScrollView(this);
        TextView tv = new TextView(this);
        tv.setTextSize(12);
        tv.setText(sb.toString());
        tv.setPadding(30, 20, 30, 20);
        sv.addView(tv);
        new AlertDialog.Builder(this)
                .setTitle(R.string.log_label)
                .setView(sv)
                .setPositiveButton("关闭", null)
                .show();
    }

    private String maskPhone(String p) {
        if (p == null || p.isEmpty()) {
            return "未知号码";
        }
        if (p.length() < 7) {
            return p;
        }
        return p.substring(0, 3) + "****" + p.substring(p.length() - 4);
    }

    private static void append(StringBuilder sb, String text) {
        if (sb.length() > 0) {
            sb.append("；");
        }
        sb.append(text);
    }

    // ---------- 白名单 ----------
    private void applyBatteryWhitelist() {
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        if (pm != null && pm.isIgnoringBatteryOptimizations(getPackageName())) {
            Toast.makeText(this, "已在电池优化白名单", Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            Intent i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
            i.setData(Uri.parse("package:" + getPackageName()));
            startActivity(i);
        } catch (Exception e) {
            try {
                startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
            } catch (Exception e2) {
                Toast.makeText(this, "请在系统设置中手动加入白名单", Toast.LENGTH_LONG).show();
            }
        }
    }

    private void requestNotifPermission() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }
}
