"""Tüm ayarlar tek yerde. Risk limitleri burada SABİTTİR; hiçbir ajan bunları değiştiremez."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RiskLimits:
    max_position_pct: float = 0.10      # tek pozisyon en fazla portföyün %10'u
    max_risk_per_trade_pct: float = 0.01  # stop-loss tetiklenirse en fazla portföyün %1'i kaybedilir
    max_open_positions: int = 4
    max_daily_loss_pct: float = 0.03    # gün içinde %3 kayıpta yeni işlem açılmaz
    min_reward_risk: float = 1.5        # hedef/stop oranı en az 1.5
    max_stop_distance_pct: float = 0.12  # stop, girişten en fazla %12 uzakta olabilir
    min_confidence: float = 0.6         # yönetici güveni bunun altındaysa işlem yok


@dataclass(frozen=True)
class Settings:
    exchange: str = "binance"
    quote: str = "USDT"
    universe_size: int = 40          # hacme göre taranacak parite sayısı
    candidates_per_cycle: int = 3    # tarayıcının seçeceği aday sayısı
    timeframe: str = "1h"
    candles: int = 200
    starting_balance: float = 1000.0
    fee_pct: float = 0.001           # %0.1 işlem ücreti (her yön)
    model: str = "claude-opus-5-5"
    effort: str = "medium"
    data_dir: str = "data"
    excluded_bases: tuple = ("USDC", "FDUSD", "TUSD", "DAI", "USDP", "EUR", "BUSD", "USDE")
    risk: RiskLimits = field(default_factory=RiskLimits)


SETTINGS = Settings()
