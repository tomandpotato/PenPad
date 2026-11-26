package com.penpad.app;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;
import android.os.SystemClock;
import android.view.MotionEvent;
import android.view.View;

/**
 * 压在视频画面上层的「本地墨迹」。
 *
 * 为什么要有它：笔事件 1~3ms 就到 PC 了，但画面绕一圈回来要 40~80ms，
 * 而且这个延迟还在抖。手觉得线该到这儿了、屏幕上还差一截，差多少还忽大忽小
 * —— 数位屏最难忍的不是「卡」，是「飘」。
 *
 * 这一层在平板本地按笔尖轨迹先描一段线，跟手是 0 延迟；真实画面到了之后
 * 它自己淡掉。这就是 iPad Pencil 预测笔迹那一套：先让眼睛看到回应，
 * 再等真实画面追上。
 *
 * 做法上不预测未来，只画「刚刚发生过」的一小段（默认 120ms）：
 * 预测线跑偏会画出不存在的东西，而回看一小段永远不会错——最坏情况是
 * 和真实笔迹短暂重叠，淡出之后就一致了。
 */
public class InkOverlay extends View {

    /** 本地墨迹存活多久。PC 那一圈回来 40~80ms，这段之后真实笔迹已经接上。 */
    private static final float FADE_MS = 120f;
    /** 环形缓冲容量：240Hz 笔 × 0.12s ≈ 30 个点，512 有十倍余量。 */
    private static final int MAX_POINTS = 512;

    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint trailEdge = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint trailInk = new Paint(Paint.ANTI_ALIAS_FLAG);

    // 环形缓冲：最近若干笔尖采样点
    private final float[] px = new float[MAX_POINTS];
    private final float[] py = new float[MAX_POINTS];
    private final float[] pp = new float[MAX_POINTS];
    private final long[] pt = new long[MAX_POINTS];
    private int head = 0;       // 下一个写入位置
    private int count = 0;

    private float nx = 0.5f;
    private float ny = 0.5f;
    private float pressure = 0f;
    private boolean down = false;
    private boolean visible = false;
    // 总开关。关掉之后连 invalidate 都不做——这个覆盖层是全屏的，
    // 每来一个笔事件都重绘一次，不需要的时候别让它有任何开销。
    private boolean enabled = true;

    private final Rect curRect = new Rect();
    private final Rect lastRect = new Rect();
    private final Rect tmp = new Rect();

    public InkOverlay(Context context) {
        super(context);
        setWillNotDraw(false);
        setFocusable(false);
        setClickable(false);

        ring.setStyle(Paint.Style.STROKE);
        ring.setStrokeWidth(dp(1.4f));
        ring.setColor(0xFFFFFFFF);

        trailEdge.setStyle(Paint.Style.STROKE);
        trailEdge.setStrokeCap(Paint.Cap.ROUND);
        trailEdge.setStrokeJoin(Paint.Join.ROUND);
        trailEdge.setColor(0x66101010);          // 半透明深色描边，浅色画布上也看得见

        trailInk.setStyle(Paint.Style.STROKE);
        trailInk.setStrokeCap(Paint.Cap.ROUND);
        trailInk.setStrokeJoin(Paint.Join.ROUND);
        trailInk.setColor(0xFFFFFFFF);           // 白色本体
    }

    private float dp(float v) {
        return v * getResources().getDisplayMetrics().density;
    }

    /** 总开关：用户可以在画面上把本地墨迹彻底关掉。 */
    public void setOverlayEnabled(boolean on) {
        if (this.enabled == on) return;
        this.enabled = on;
        if (!on) {
            this.visible = false;
            clearTrail();
        }
        invalidate();
    }

    public boolean isOverlayEnabled() {
        return enabled;
    }

    private void clearTrail() {
        head = 0;
        count = 0;
        curRect.setEmpty();
        lastRect.setEmpty();
    }

    private void pushPoint(float x, float y, float p) {
        px[head] = x;
        py[head] = y;
        pp[head] = p;
        pt[head] = SystemClock.uptimeMillis();
        head = (head + 1) % MAX_POINTS;
        if (count < MAX_POINTS) count++;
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
        if (touching) {
            pushPoint(nx, ny, pressure);
        }
        // 只重绘「新位置 + 上一帧画过的区域」：全屏 invalidate 在 2560x1600 上
        // 每个笔事件都要重新合成一整层，代价会直接加到延迟里。
        tmp.set(lastRect);
        tmp.union(pointBounds(nx, ny));
        if (!tmp.isEmpty()) {
            invalidate(tmp.left, tmp.top, tmp.right, tmp.bottom);
        } else {
            invalidate();
        }
    }

    public void hide() {
        if (!visible) return;
        this.visible = false;
        clearTrail();
        invalidate();
    }

    private Rect pointBounds(float x, float y) {
        float w = getWidth();
        float h = getHeight();
        if (w <= 0 || h <= 0) { tmp.setEmpty(); return tmp; }
        float cx = x * w;
        float cy = y * h;
        float r = dp(26f);                    // 覆盖光环 + 最粗线宽
        tmp.set((int) (cx - r), (int) (cy - r), (int) (cx + r), (int) (cy + r));
        return tmp;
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
        if (!enabled) {
            lastRect.setEmpty();
            return;
        }
        float w = getWidth();
        float h = getHeight();
        if (w <= 0 || h <= 0) return;

        final long now = SystemClock.uptimeMillis();
        curRect.setEmpty();
        drawTrail(canvas, now, w, h);
        drawRing(canvas, w, h);

        // 这一帧画过的地方，下一帧要重绘一次才能把过期的墨迹擦掉。
        //
        // 但驱动重绘的条件必须是「墨迹还活着」，不能是「这一帧画了东西」：
        // 光圈是一直在画的（curRect 永远非空），拿 curRect 当条件就变成
        // 只要笔停在屏上就每帧重绘、永不停止——把 UI 线程和 GPU 拖住，
        // 解码和上屏跟着掉帧。这个 bug 在 01:53 那版里实打实存在过。
        lastRect.set(curRect);
        if (hasLiveTrail(now) && !curRect.isEmpty() && !isInEditMode()) {
            postInvalidateOnAnimation(curRect.left, curRect.top,
                    curRect.right, curRect.bottom);
        }
    }

    /** 最新那个采样点还在淡出窗口内吗——这才是「需要继续重绘」的唯一理由。 */
    private boolean hasLiveTrail(long now) {
        if (count < 2) return false;
        int newest = (head - 1 + MAX_POINTS) % MAX_POINTS;
        return (now - pt[newest]) <= FADE_MS;
    }

    private void drawTrail(Canvas canvas, long now, float w, float h) {
        if (count < 2) return;
        int oldest = (head - count + MAX_POINTS) % MAX_POINTS;
        int prev = -1;
        for (int i = 0; i < count; i++) {
            int idx = (oldest + i) % MAX_POINTS;
            long age = now - pt[idx];
            if (age > FADE_MS) {
                prev = -1;                    // 断开：过期点不能和后面的点连线
                continue;
            }
            if (prev >= 0) {
                long midAge = (pt[idx] + pt[prev]) / 2;
                long useAge = Math.max(0L, now - midAge);
                float k = 1f - (float) useAge / FADE_MS;      // 1 = 最新，0 = 即将消失
                if (k < 0f) k = 0f;
                float x0 = px[prev] * w, y0 = py[prev] * h;
                float x1 = px[idx] * w, y1 = py[idx] * h;
                float pm = (pp[idx] + pp[prev]) * 0.5f;
                float width = dp(1.2f + 2.6f * pm);
                int a = (int) (200 * k);
                trailEdge.setAlpha((int) (a * 0.45f));
                trailEdge.setStrokeWidth(width + dp(2.0f));
                canvas.drawLine(x0, y0, x1, y1, trailEdge);
                trailInk.setAlpha(a);
                trailInk.setStrokeWidth(width);
                canvas.drawLine(x0, y0, x1, y1, trailInk);
                addToRect(x0, y0, width);
                addToRect(x1, y1, width);
            }
            prev = idx;
        }
    }

    private void addToRect(float x, float y, float width) {
        int pad = (int) (width * 0.5f + dp(4f));
        curRect.union((int) x - pad, (int) y - pad, (int) x + pad, (int) y + pad);
    }

    private void drawRing(Canvas canvas, float w, float h) {
        if (!visible) return;
        float x = nx * w;
        float y = ny * h;
        float base = down ? dp(7f) : dp(5f);
        float extra = down ? dp(12f) * pressure : 0f;
        float r = base + extra;
        ring.setAlpha(down ? 190 : 110);
        ring.setStrokeWidth(down ? dp(1.6f) : dp(1.1f));
        canvas.drawCircle(x, y, r, ring);
        addToRect(x, y, r * 2f);
    }
}
