package io.github.shengmojiaogexing.openflashtrigger;

import java.util.ArrayList;
import java.util.List;
import io.github.shengmojiaogexing.openflashtrigger.BleLightProtocols.TriggerMirrorEvent.FlashPulse;
import io.github.shengmojiaogexing.openflashtrigger.BleLightProtocols.TriggerMirrorEvent.GroupProp;

/** Record dispatches without starting Android, scanning nearby devices or performing I/O. */
class BleLightManager {
    public static final BleLightManager INSTANCE = new BleLightManager();
    static final List<Integer> pulses = new ArrayList<>();
    public void triggerFlashPulse(BoundLight light, Integer peak, Integer color) {
        pulses.add(light.getBoundGroup());
    }
    public void armFlashStandby(BoundLight light) {}
}

public class Mirror {
    private static final LightSynergyEngine engine = LightSynergyEngine.INSTANCE;

    private static void pulse(int target, Integer... expected) {
        BleLightManager.pulses.clear();
        engine.onRemoteTriggerEvent(new FlashPulse(9, 1, target, 50, 5600, 90));
        if (!BleLightManager.pulses.equals(List.of(expected))) {
            throw new AssertionError("target " + target + " selected " + BleLightManager.pulses);
        }
        System.out.println("pulse " + target + " -> " + BleLightManager.pulses);
    }

    private static void power(int index, int wire, int value, int expected) {
        engine.onRemoteTriggerEvent(new GroupProp(index, wire, TriggerProtocol.RF_KEY_POWER, value));
        var group = engine.getGroup(0);
        if (group.getPowerRaw() != expected || group.getPowerSource() != PowerSource.MIRROR) {
            throw new AssertionError("input " + value + " yielded " + group);
        }
    }

    public static void main(String[] args) {
        for (int n = 0; n <= 130; n++) {
            power(0, 10, n, n);
            if (n >= 100 && n % 10 == 0) System.out.println("power " + n + " -> " + engine.getGroup(0).getPowerText());
        }
        for (int n = 131; n < 254; n++) power(0, 10, n, 130);
        power(-1, 10, 10, 130); // mismatched wire vs UI index
        power(-2, 40, 10, 130);
        power(0, 10, 254, 254);
        power(0, 10, 255, 255);
        for (int group = -1; group < 2; group++) {
            engine.upsertLight(new BoundLight("local" + group, "fixture", LightBrand.INKEE_GC, group,
                SyncPolicy.FLASH, LightWorkMode.CCT, true, 50, 5600, 0, 0, 0, 1, 1, 90, 0, 2, 0, "", "", false));
        }
        pulse(-1, 1); // A is OFF
        power(-1, 80, 30, 30);
        if (!engine.getLastMirrorLog().equals("已接收：全部组功率 1/8")) {
            throw new AssertionError("all-group status: " + engine.getLastMirrorLog());
        }
        pulse(0, 0);
        if (!engine.getLastMirrorLog().equals("已接收闪光脉冲：阶段 1，亮度 50%，色温 5600 K")) {
            throw new AssertionError("pulse status: " + engine.getLastMirrorLog());
        }
        pulse(1, 1);
        pulse(-1, 0, 1);
        for (int target : new int[]{6, -2, -3, 99}) pulse(target);
    }
}
