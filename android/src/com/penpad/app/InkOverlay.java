package com.penpad.app;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;

/**
 * 压在视频画面上层的「本地笔尖」。
 *
 * 为什么要有它：笔事件 1~3ms 就到 PC 了，但画面绕一圈回来要 25~50ms，
 * 而且这个延迟本身还在抖。你手觉得线该到这儿了、屏幕上还差一截，
 * 差多少还忽大忽小——数位屏最难忍的不是「卡」，是「飘」。
 *
 * 这一层在平板本地画，跟手是 0 延迟，先给眼睛一个锚点，
 * PC 那边的真实笔迹随后补上，手感就不飘了。
 */
public class InkOverlay extends View {

    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint dot = new Paint(Paint.ANTI_ALIAS_FLAG);

    private float nx = 0.5f;
    private float ny = 0.5f;
    private float pressure = 0f;
    private boolean down = false;
    private boolean visible = false;
    // 总开关。关掉之后连 invalidate 都不做——这个覆盖层是全屏的，
    // 每来一个笔事件都重绘一次，不需要的时候别让它有任何开销。
    private boolean enabled = true;

    public InkOverlay(Context context) {
        super(context);
        setWillNotDraw(false);
        setFocusable(false);
        setClickable(false);

        ring.setStyle(Paint.Style.STROKE);
        ring.setStrokeWidth(dp(1.6f));
        ring.setColor(0xFFFFFFFF);

        dot.setStyle(Paint.Style.FILL);
        dot.setColor(0xFFFFFFFF);
    }

    private float dp(float v) {
        return v * getResources().getDisplayMetrics().density;
    }

    /** 总开关：用户可以在画面上把光圈彻底关掉。 */
    public void setOverlayEnabled(boolean on) {
        if (this.enabled == on) return;
        this.enabled = on;
        if (!on) this.visible = false;
        invalidate();
    }

    public boolean isOverlayEnabled() {
        return enabled;
    }

    /** 坐标是 0..1 归一化，等 onDraw 时再乘真实宽高，避免测量前后尺寸不一致。 */
    public void update(float x, float y, boolean touching, float p) {
        if (!enabled) {
            if (visible) hide();
            return;
        }
        this.nx = x;
        this.ny = y;
        this.down = touching;
        this.pressure = Math.max(0f, Math.min(1f, p));
        this.visible = true;
        invalidate();
    }

    public void hide() {
        if (!visible) return;
        this.visible = false;
        invalidate();
    }

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        // 绝不消费触摸：事件要继续往下冒泡给 SurfaceView / Activity，
        // 这里只负责画，不负责收。
        return false;
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        if (!enabled || !visible) return;

        float w = getWidth();
        float h = getHeight();
        if (w <= 0 || h <= 0) return;

        float x = nx * w;
        float y = ny * h;

        float base = down ? dp(8f) : dp(6f);
        float extra = down ? dp(14f) * pressure : 0f;
        float r = base + extra;

        ring.setAlpha(down ? 220 : 120);
        ring.setStrokeWidth(down ? dp(1.8f) : dp(1.2f));
        canvas.drawCircle(x, y, r, ring);

        dot.setAlpha(down ? 220 : 140);
        canvas.drawCircle(x, y, dp(1.7f), dot);
    }
}
