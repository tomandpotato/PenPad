package com.penpad.app;

import android.app.Activity;
import android.os.Bundle;
import android.text.Html;
import android.util.TypedValue;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * 平板端使用说明。
 *
 * 为什么要有它：买家装在平板上的第一件事往往不是「画」，而是「黑屏了怎么办」。
 * 这份说明只讲平板这一侧能做的事（怎么连、光圈是什么、压感为什么没有）；
 * 电脑端那本完整说明书在 PenPad.exe 的「说明书 F1」里。
 */
public class HelpActivity extends Activity {

    private static final String HTML =
            "<b><font color=\"#5CC8FF\">PenPad 使用说明</font></b><br><br>"
            + "<b>一、平板黑屏 / 连不上</b><br>"
            + "1. 数据线插好，下拉通知栏，把「USB 用途」改成「USB 共享网络」<br>"
            + "2. 电脑上打开 PenPad.exe，点「开始串流」<br>"
            + "3. 把 PenPad 从最近任务里划掉，重新点开<br><br>"
            + "<b>二、WiFi 模式要配对码</b><br>"
            + "码在电脑程序目录的 token.txt 里，输一次就记住了。USB 连线时不需要。<br><br>"
            + "<b>三、右上角那个 ◎ 是什么</b><br>"
            + "笔尖光圈。它是本机叠加的 0 延迟锚点：关掉之后笔迹照样进电脑，"
            + "只是笔尖视觉会比手慢大约 19ms。画细节的时候建议关掉。<br><br>"
            + "<b>四、笔和压感</b><br>"
            + "普通电容笔画出来是等宽线，这是笔本身的硬件限制，不是没连上。<br>"
            + "用 Clip Studio / SAI 的，需要在电脑上装 Wintab 通道（详见电脑说明书第五节）。<br><br>"
            + "<b>五、延迟</b><br>"
            + "USB 直连时画面约 19ms 是硬件编码 + 硬解的硬件成本，专业数位屏也在这个水平，不是 bug。<br><br>"
            + "<b>六、完整说明书在电脑上</b><br>"
            + "PenPad.exe 主窗口右下角「说明书 F1」，或直接按 F1。<br><br>"
            + "<br><font color=\"#7A8296\">（按返回键关闭本页）</font>";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        enterFullscreen();

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF0E1016);

        ScrollView sv = new ScrollView(this);
        sv.setFillViewport(true);
        TextView tv = new TextView(this);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        tv.setTextColor(0xFFD5DAE6);
        tv.setLineSpacing(dp(7), 1.0f);
        tv.setPadding(dpi(34), dpi(28), dpi(34), dpi(44));
        tv.setText(Html.fromHtml(HTML, Html.FROM_HTML_MODE_LEGACY));
        sv.addView(tv);

        root.addView(sv, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);
    }

    private int dpi(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private float dp(float v) {
        return v * getResources().getDisplayMetrics().density;
    }

    private void enterFullscreen() {
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            enterFullscreen();
        }
    }
}
