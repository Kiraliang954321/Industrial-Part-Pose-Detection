from yolo_conveyor.edge_runtime.device_stats import DeviceStats


def thermal_zone(root, index, name, temperature):
    zone = root / f"thermal_zone{index}"
    zone.mkdir()
    (zone / "type").write_text(name, encoding="ascii")
    (zone / "temp").write_text(temperature, encoding="ascii")


def test_linux_metrics_and_shared_one_second_sample(tmp_path):
    now = [0.0]
    stats = DeviceStats(tmp_path, tmp_path, lambda: now[0])
    thermal_zone(tmp_path, 0, "gpu-thermal", "66000")
    thermal_zone(tmp_path, 1, "cpu-thermal", "51000")
    thermal_zone(tmp_path, 2, "soc-thermal", "48250")
    stat = tmp_path / "stat"
    stat.write_text("cpu  10 0 10 80 0 0 0 0 1 0\n", encoding="ascii")
    (tmp_path / "meminfo").write_text("MemTotal: 2048 kB\nMemAvailable: 512 kB\n", encoding="ascii")
    first = stats.snapshot()
    assert first == {"cpu_percent": None, "memory_used_mib": 1.5,
                     "memory_total_mib": 2.0, "temperature_c": 48.2}
    first["temperature_c"] = -1
    stat.write_text("cpu  40 0 10 140 10 0 0 0 20 0\n", encoding="ascii")
    now[0] += 0.9
    assert stats.snapshot()["cpu_percent"] is None
    assert stats.snapshot()["temperature_c"] == 48.2
    now[0] += 0.1
    assert stats.snapshot()["cpu_percent"] == 30.0


def test_unavailable_and_malformed_sensors(tmp_path):
    stats = DeviceStats(tmp_path / "missing", tmp_path / "missing")
    assert all(value is None for value in stats.snapshot().values())
    (tmp_path / "stat").write_text("cpu0 1 1 1 1", encoding="ascii")
    (tmp_path / "meminfo").write_text("MemTotal: 100 kB\n", encoding="ascii")
    thermal_zone(tmp_path, 0, "soc-thermal", "offline")
    thermal_zone(tmp_path, 1, "gpu-thermal", "43000")
    assert all(value is None for value in DeviceStats(tmp_path, tmp_path).snapshot().values())
    thermal_zone(tmp_path, 2, "cpu-thermal", "49100")
    assert DeviceStats(tmp_path, tmp_path).snapshot()["temperature_c"] == 49.1
