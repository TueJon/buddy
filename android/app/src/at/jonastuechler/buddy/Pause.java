package at.jonastuechler.buddy;

/** Finds the end of a request in tenths of a second of loudness, relative to the noise in the room. */
final class Pause {
    private double room = -1;
    private int loud, quiet, all;
    boolean spoken;

    boolean over(double level) {
        all++;
        if (room < 0) room = level;
        // The room follows quickly down and slowly up, so that speech does not become the room.
        room = level < room ? level : Math.min(room * 1.01 + 0.5, level);
        boolean voice = level > Math.max(room * 3, 150);
        loud = voice ? loud + 1 : 0;
        quiet = voice ? 0 : quiet + 1;
        if (loud >= 2) spoken = true;
        return spoken ? quiet >= 15 : all >= 80;
    }
}
