"""Pure PIRA runtime guard decisions. This module does not launch processes."""
import math

GIB = 1024 ** 3
MIB = 1024 ** 2


class Guard:
    def __init__(self, baseline_compressor, baseline_swapouts):
        self.baseline_compressor = self._number(baseline_compressor)
        self.baseline_swapouts = self._number(baseline_swapouts)
        self.compressor_streak = 0

    @staticmethod
    def _number(value):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid or unavailable safety sample")
        return value

    def sample(self, row):
        """Return a stop reason or None; missing measurements fail closed."""
        try:
            pressure = self._number(row["pressure"])
            host = self._number(row["native_bytes"])
            process = self._number(row["process_footprint_bytes"])
            compressor = self._number(row["compressor_bytes"])
            swapouts = self._number(row["swapouts"])
        except (ValueError, KeyError, TypeError):
            return "required safety sample unavailable"
        if host == 0 or process == 0:
            return "required safety sample unavailable"
        self.compressor_streak = self.compressor_streak + 1 if compressor - self.baseline_compressor > 512 * MIB else 0
        if pressure != 1:
            return "memory pressure is not normal"
        if host > 13 * GIB:
            return "host physical footprint exceeds 13 GiB"
        if process > 6.5 * GIB:
            return "runtime physical footprint exceeds 6.5 GiB"
        if swapouts != self.baseline_swapouts:
            return "swapout count changed"
        if self.compressor_streak >= 2:
            return "compressor growth exceeds 512 MiB for two samples"
        return None
