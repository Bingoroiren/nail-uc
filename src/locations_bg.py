# -*- coding: utf-8 -*-
"""
TỌA ĐỘ CÁC TỈNH THÀNH & CỤM ĐÔ THỊ TRỌNG ĐIỂM TẠI BULGARIA (BG)
=================================================================
Bao phủ toàn bộ 28 tỉnh (Oblasts) và các đô thị/khu nghỉ dưỡng lớn ở Bulgaria
để quét Google Maps không bỏ sót khu vực ngoài Sofia.
"""

LOCATIONS = [
    # Sofia Capital & Districts (Zoom 12-13 để vét sâu thủ đô)
    {"region": "Sofia (Capital)", "name": "Sofia Center", "lat": 42.6977, "lng": 23.3219, "zoom": 13},
    {"region": "Sofia (Capital)", "name": "Sofia Mladost & Studentski", "lat": 42.6500, "lng": 23.3740, "zoom": 13},
    {"region": "Sofia (Capital)", "name": "Sofia Lyulin & Nadezhda", "lat": 42.7180, "lng": 23.2550, "zoom": 13},
    {"region": "Sofia (Capital)", "name": "Sofia Lozenets & Vitosha", "lat": 42.6620, "lng": 23.3050, "zoom": 13},
    {"region": "Sofia (Capital)", "name": "Sofia Druzhba & Slatina", "lat": 42.6690, "lng": 23.4020, "zoom": 13},
    {"region": "Sofia (Capital)", "name": "Sofia Ovcha Kupel & Krasno Selo", "lat": 42.6810, "lng": 23.2680, "zoom": 13},

    # Major Cities (Plovdiv, Varna, Burgas)
    {"region": "Plovdiv", "name": "Plovdiv Center", "lat": 42.1354, "lng": 24.7453, "zoom": 12},
    {"region": "Plovdiv", "name": "Plovdiv Trakia & Maritsa", "lat": 42.1380, "lng": 24.7900, "zoom": 13},
    {"region": "Plovdiv", "name": "Asenovgrad", "lat": 42.0080, "lng": 24.8773, "zoom": 13},
    {"region": "Plovdiv", "name": "Karlovo", "lat": 42.6431, "lng": 24.8058, "zoom": 13},

    {"region": "Varna", "name": "Varna Center", "lat": 43.2141, "lng": 27.9147, "zoom": 12},
    {"region": "Varna", "name": "Varna Golden Sands & Vinitsa", "lat": 43.2850, "lng": 28.0410, "zoom": 13},
    {"region": "Varna", "name": "Varna Vladislavovo & Industrial", "lat": 43.2310, "lng": 27.8480, "zoom": 13},

    {"region": "Burgas", "name": "Burgas Center", "lat": 42.5048, "lng": 27.4626, "zoom": 12},
    {"region": "Burgas", "name": "Sunny Beach & Nesebar", "lat": 42.6950, "lng": 27.7100, "zoom": 13},
    {"region": "Burgas", "name": "Pomorie", "lat": 42.5590, "lng": 27.6430, "zoom": 13},
    {"region": "Burgas", "name": "Sozopol", "lat": 42.4170, "lng": 27.6960, "zoom": 13},

    # Remaining Provincial Capitals (All 28 Oblasts covered)
    {"region": "Ruse", "name": "Ruse", "lat": 43.8356, "lng": 25.9657, "zoom": 12},
    {"region": "Stara Zagora", "name": "Stara Zagora", "lat": 42.4258, "lng": 25.6345, "zoom": 12},
    {"region": "Stara Zagora", "name": "Kazanlak", "lat": 42.6194, "lng": 25.3930, "zoom": 13},
    {"region": "Pleven", "name": "Pleven", "lat": 43.4170, "lng": 24.6067, "zoom": 12},
    {"region": "Sliven", "name": "Sliven", "lat": 42.6817, "lng": 26.3229, "zoom": 12},
    {"region": "Dobrich", "name": "Dobrich", "lat": 43.5726, "lng": 27.8273, "zoom": 12},
    {"region": "Dobrich", "name": "Balchik & Albena", "lat": 43.4070, "lng": 28.1630, "zoom": 13},
    {"region": "Shumen", "name": "Shumen", "lat": 43.2712, "lng": 26.9361, "zoom": 12},
    {"region": "Pernik", "name": "Pernik", "lat": 42.6052, "lng": 23.0378, "zoom": 12},
    {"region": "Haskovo", "name": "Haskovo", "lat": 41.9344, "lng": 25.5554, "zoom": 12},
    {"region": "Haskovo", "name": "Dimitrovgrad", "lat": 42.0500, "lng": 25.6000, "zoom": 13},
    {"region": "Yambol", "name": "Yambol", "lat": 42.4842, "lng": 26.5035, "zoom": 12},
    {"region": "Pazardzhik", "name": "Pazardzhik", "lat": 42.1928, "lng": 24.3336, "zoom": 12},
    {"region": "Pazardzhik", "name": "Velingrad", "lat": 42.0275, "lng": 23.9917, "zoom": 13},
    {"region": "Blagoevgrad", "name": "Blagoevgrad", "lat": 42.0209, "lng": 23.0943, "zoom": 12},
    {"region": "Blagoevgrad", "name": "Bansko", "lat": 41.8404, "lng": 23.4857, "zoom": 13},
    {"region": "Blagoevgrad", "name": "Sandanski", "lat": 41.5667, "lng": 23.2833, "zoom": 13},
    {"region": "Blagoevgrad", "name": "Petrich", "lat": 41.3983, "lng": 23.2072, "zoom": 13},
    {"region": "Veliko Tarnovo", "name": "Veliko Tarnovo", "lat": 43.0757, "lng": 25.6172, "zoom": 12},
    {"region": "Veliko Tarnovo", "name": "Gorna Oryahovitsa", "lat": 43.1278, "lng": 25.7017, "zoom": 13},
    {"region": "Veliko Tarnovo", "name": "Svishtov", "lat": 43.6196, "lng": 25.3503, "zoom": 13},
    {"region": "Vratsa", "name": "Vratsa", "lat": 43.2102, "lng": 23.5529, "zoom": 12},
    {"region": "Gabrovo", "name": "Gabrovo", "lat": 42.8742, "lng": 25.3187, "zoom": 12},
    {"region": "Vidin", "name": "Vidin", "lat": 43.9962, "lng": 22.8679, "zoom": 12},
    {"region": "Kyustendil", "name": "Kyustendil", "lat": 42.2869, "lng": 22.6939, "zoom": 12},
    {"region": "Kyustendil", "name": "Dupnitsa", "lat": 42.2653, "lng": 23.1167, "zoom": 13},
    {"region": "Kardzhali", "name": "Kardzhali", "lat": 41.6338, "lng": 25.3777, "zoom": 12},
    {"region": "Montana", "name": "Montana", "lat": 43.4085, "lng": 23.2257, "zoom": 12},
    {"region": "Targovishte", "name": "Targovishte", "lat": 43.2512, "lng": 26.5721, "zoom": 12},
    {"region": "Lovech", "name": "Lovech", "lat": 43.1370, "lng": 24.7142, "zoom": 12},
    {"region": "Silistra", "name": "Silistra", "lat": 44.1147, "lng": 27.2672, "zoom": 12},
    {"region": "Smolyan", "name": "Smolyan", "lat": 41.5774, "lng": 24.7011, "zoom": 12},
    {"region": "Razgrad", "name": "Razgrad", "lat": 43.5337, "lng": 26.5241, "zoom": 12},
    {"region": "Sofia Oblast", "name": "Samokov", "lat": 42.3370, "lng": 23.5528, "zoom": 13},
    {"region": "Sofia Oblast", "name": "Botevgrad", "lat": 42.9072, "lng": 23.7917, "zoom": 13},
]
