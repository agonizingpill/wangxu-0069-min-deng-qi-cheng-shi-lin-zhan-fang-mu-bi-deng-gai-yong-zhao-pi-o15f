"""Seed two exhibit fixture scopes and calibrated synthetic shade cases."""
from random import Random


def seed(conn):
    conn.execute("INSERT INTO exhibit_scopes VALUES ('HALL-A','珠河展室甲户签域'),('HALL-B','珠河展室乙户签域') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO wall_fixtures VALUES ('LIGHT-A','HALL-A','narrow',3000,18,430,40,.40),"
                 "('LIGHT-B','HALL-B','narrow',3000,18,430,40,.40) ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO shade_families VALUES ('LOT-WOOD','仿木罩板试装'),('LOT-COOL','冷光另批'),"
                 "('LOT-DARK','深色装饰罩料') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO shade_lots VALUES ('SHADE-WOOD-1','LOT-WOOD',1,'narrow',3000,.74,.30,4),"
                 "('SHADE-COOL-1','LOT-COOL',1,'narrow',4500,.74,.30,4),"
                 "('SHADE-DARK-1','LOT-DARK',1,'narrow',3000,.16,.89,10) ON CONFLICT DO NOTHING")
    rng=Random(6923)
    rows=[]
    for i in range(128):
        tr,haze,rim,gap,flux=rng.uniform(.15,.92),rng.uniform(.10,.92),rng.uniform(2,13),rng.uniform(12,25),rng.uniform(320,530)
        visibility=float(min(.99,max(.015,.42+.65*tr-.56*haze-.014*rim+.006*gap+rng.uniform(-.04,.04))))
        lux=float(max(1,flux*.35*tr*(1-.45*haze)-1.4*rim+rng.uniform(-6,6)))
        rows.append((f"LUX-{i:03}",tr,haze,rim,gap,flux,visibility,lux))
    with conn.cursor() as cursor:
        cursor.executemany("INSERT INTO measured_profiles VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",rows)
    seed_trials(conn)


def seed_trials(conn):
    """Exposure grades, frequent/rare 3000K wood lots and retained-sample bands."""
    conn.execute(
        "INSERT INTO shade_trial_grades VALUES "
        "('EXPOSURE-1','一档低照',60,1),('EXPOSURE-2','二档中照',90,2),('EXPOSURE-3','三档高照',120,3) "
        "ON CONFLICT DO NOTHING"
    )
    # Two more narrow/3000K lots so an unknown piece has genuine alternatives.
    conn.execute(
        "INSERT INTO shade_families VALUES ('LOT-WOOD-B','仿木罩板次批'),('LOT-WOOD-C','仿木罩板返修批') "
        "ON CONFLICT DO NOTHING"
    )
    conn.execute(
        "INSERT INTO shade_lots VALUES "
        "('SHADE-WOOD-2','LOT-WOOD-B',1,'narrow',3000,.70,.34,5),"
        "('SHADE-WOOD-3','LOT-WOOD-C',1,'narrow',3000,.78,.26,3) "
        "ON CONFLICT DO NOTHING"
    )
    # Common lots are over-represented in the ledger; rare lots are seen seldom.
    conn.execute(
        "INSERT INTO shade_lot_frequencies(lot_code,occurrences) VALUES "
        "('SHADE-WOOD-1',45),('SHADE-WOOD-2',12),('SHADE-WOOD-3',3) "
        "ON CONFLICT (lot_code) DO UPDATE SET occurrences=EXCLUDED.occurrences"
    )
    # Retained photometric bands per lot and exposure grade (min/max/samples).
    retained = {
        "SHADE-WOOD-1": {"EXPOSURE-1": (36, 44, 12), "EXPOSURE-2": (74, 88, 12), "EXPOSURE-3": (118, 140, 12)},
        "SHADE-WOOD-2": {"EXPOSURE-1": (30, 38, 8), "EXPOSURE-2": (62, 76, 8), "EXPOSURE-3": (100, 122, 8)},
        "SHADE-WOOD-3": {"EXPOSURE-1": (42, 51, 5), "EXPOSURE-2": (86, 101, 5), "EXPOSURE-3": (136, 160, 5)},
    }
    rows = [
        (lot, grade, low, high, count)
        for lot, bands in retained.items()
        for grade, (low, high, count) in bands.items()
    ]
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO shade_retained_samples VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT (lot_code,grade_code) DO NOTHING",
            rows,
        )
