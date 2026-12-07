"""Vertical configuration for the 4 supported business verticals."""
from __future__ import annotations

VERTICAL_CONFIG = {
    "med_spa": {
        "display_name": "Med Spa",
        "keywords": ["medspa", "medical spa", "aesthetics", "botox", "filler", "laser", "injector", "aesthetic", "med spa"],
        "subtypes": {
            "full_service": "Full-service med spa",
            "injector_suite": "Aesthetic injector suite",
            "laser_clinic": "Laser / skin clinic",
        },
        "unit_label": "treatment",
        "unit_plural": "treatments",
        "software_systems": "Aesthetic Record, Boulevard, or Vagaro",
        "profile_fields": [
            {"key": "treatment_types", "label": "Treatment types offered", "type": "multiselect",
             "options": ["Botox/fillers", "Laser hair removal", "Facials/skincare", "Body contouring", "Microneedling", "Chemical peels"]},
            {"key": "provider_count", "label": "Number of providers (injectors, nurses, aestheticians)", "type": "number"},
            {"key": "treatment_rooms", "label": "Number of treatment rooms", "type": "number"},
            {"key": "avg_treatment_price", "label": "Average treatment price ($)", "type": "number"},
            {"key": "rebooking_rate", "label": "Rebooking rate — % who rebook before leaving", "type": "number"},
            {"key": "new_client_pct", "label": "% of clients who are new (vs. returning)", "type": "number"},
        ],
        "checkin_fields": ["revenue", "new_clients", "returning_clients", "rebooking_rate"],
        "key_metrics": ["rebooking_rate", "provider_utilization", "revenue_per_treatment", "client_return_rate"],
        "action_types": ["membership_program", "rebooking_protocol", "treatment_bundle", "referral_program", "off_peak_fill"],
        "seasonal_peaks": ["11", "12", "02"],
        "seasonal_dips": ["01", "08"],
        "seasonal_labels": {
            "11": "Holiday gift card season", "12": "Holiday peak",
            "02": "Valentine's Day treatments",
            "01": "Post-holiday dip — normal", "08": "Summer travel dip — normal",
        },
        "churn_signals": [
            "Returning client gap: clients not rebooked within 90 days",
            "Rebooking rate below 40% suggests no rebooking protocol",
            "High new:returning ratio means no loyalty mechanism — acquisition treadmill",
            "Revenue per returning client declining suggests price sensitivity or perceived value drop",
        ],
        "playbook_context": (
            "Med spa owners are typically RNs, NPs, or MDs who started their own practice. "
            "They understand treatment outcomes but often lack business analytics skills. "
            "Revenue is cash-pay ($1.4M avg/year), margins 20-25%. "
            "Key levers: rebooking rate, treatment bundles, membership programs (Botox clubs), "
            "off-peak fills (Mon/Tue specials), before/after referral programs. "
            "Software: Aesthetic Record, Boulevard, Vagaro — none have AI advisory."
        ),
    },
    "lbe": {
        "display_name": "Entertainment Venue",
        "keywords": ["escape room", "axe throwing", "bowling", "trampoline", "vr arcade", "laser tag",
                     "mini golf", "entertainment", "lbe", "fec", "family entertainment", "arcade",
                     "go kart", "axe", "trampoline park"],
        "subtypes": {
            "escape_room": "Escape rooms",
            "axe_throwing": "Axe throwing",
            "bowling": "Bowling alley / entertainment center",
            "trampoline": "Trampoline park",
            "vr_arcade": "VR arcade",
            "laser_tag": "Laser tag",
            "mini_golf": "Mini golf",
            "mixed_fec": "Mixed FEC (multiple activities)",
        },
        "unit_label": "experience",
        "unit_plural": "experiences",
        "software_systems": "ROLLER, Lightspeed, or FareHarbor",
        "profile_fields": [
            {"key": "experience_types", "label": "Types of experiences offered", "type": "multiselect",
             "options": ["Escape rooms", "Axe throwing", "Bowling", "Trampoline", "VR", "Laser tag", "Mini golf", "Arcade"]},
            {"key": "room_lane_count", "label": "Number of rooms / lanes / stations", "type": "number"},
            {"key": "avg_group_size", "label": "Average group size", "type": "number"},
            {"key": "corporate_event_pct", "label": "Corporate / private events % of revenue", "type": "number"},
            {"key": "online_booking_pct", "label": "Online advance booking %", "type": "number"},
        ],
        "checkin_fields": ["revenue", "total_bookings", "unique_visitors", "corporate_events"],
        "key_metrics": ["utilization_rate", "revenue_per_experience", "corporate_revenue_pct", "repeat_visitor_rate"],
        "action_types": ["corporate_package", "birthday_bundle", "off_peak_promo", "loyalty_pass", "food_beverage_bundle"],
        "seasonal_peaks": ["11", "12", "06", "07"],
        "seasonal_dips": ["01", "02", "09"],
        "seasonal_labels": {
            "11": "Holiday peak", "12": "Holiday + school break",
            "06": "Summer break", "07": "Summer peak",
            "01": "Post-holiday dip", "02": "Winter slow — normal",
            "09": "Back-to-school slowdown",
        },
        "churn_signals": [
            "Low repeat visitor rate is structural for LBE — one-and-done is common",
            "Corporate event revenue declining suggests pricing or experience quality issue",
            "High walk-in vs. advance booking ratio means no loyalty hook",
            "Weekday vs. weekend revenue gap is normal — compare like-for-like",
        ],
        "playbook_context": (
            "LBE owners run experience-based businesses (escape rooms, axe throwing, bowling, trampoline parks). "
            "Revenue is booking/ticket based — group experiences. Key challenge: repeat visitors are rare, "
            "so corporate events and birthday packages are the loyalty engine. "
            "Key levers: corporate team-building packages, birthday bundles, off-peak weekday promos, "
            "loyalty passes for frequent visitors, food+experience upsells. "
            "Software: ROLLER, Lightspeed, FareHarbor — all booking/POS, no BI layer."
        ),
    },
    "boutique_fitness": {
        "display_name": "Fitness Studio",
        "keywords": ["martial arts", "karate", "bjj", "jiu-jitsu", "crossfit", "dance", "gymnastics",
                     "pilates", "barre", "boxing", "kickboxing", "mma", "dojo", "studio", "gym",
                     "taekwondo", "muay thai", "yoga studio", "spin", "cycling"],
        "subtypes": {
            "martial_arts": "Martial arts / Karate",
            "bjj": "BJJ / Jiu-jitsu",
            "crossfit": "CrossFit / Functional fitness",
            "dance": "Dance studio",
            "gymnastics": "Gymnastics / Tumbling",
            "pilates": "Pilates studio",
            "barre": "Barre studio",
            "boxing": "Boxing / Kickboxing / MMA",
        },
        "unit_label": "class",
        "unit_plural": "classes",
        "software_systems": "Zen Planner, Jackrabbit, or RainMaker",
        "profile_fields": [
            {"key": "discipline", "label": "Primary discipline", "type": "select",
             "options": ["Martial arts/Karate", "BJJ/Jiu-jitsu", "CrossFit", "Dance", "Gymnastics", "Pilates", "Barre", "Boxing/Kickboxing"]},
            {"key": "active_students", "label": "Current active students / members", "type": "number"},
            {"key": "classes_per_week", "label": "Classes offered per week", "type": "number"},
            {"key": "kids_adult_ratio", "label": "Approximate kids vs. adult split (e.g. 60% kids)", "type": "text"},
            {"key": "trial_conversion_rate", "label": "Trial-to-membership conversion rate (%)", "type": "number"},
            {"key": "has_belt_system", "label": "Belt / level progression system?", "type": "boolean"},
        ],
        "checkin_fields": ["revenue", "active_students", "new_trials", "cancellations", "avg_weekly_attendance"],
        "key_metrics": ["student_count", "trial_conversion", "at_risk_students", "revenue_per_class", "retention_rate"],
        "action_types": ["trial_funnel", "family_package", "early_warning_reengagement", "milestone_ceremony", "competition_team"],
        "seasonal_peaks": ["01", "09"],
        "seasonal_dips": ["06", "07", "08"],
        "seasonal_labels": {
            "01": "New Year surge — not a new baseline",
            "09": "Back-to-school enrollment bump",
            "06": "Summer drop — typical", "07": "Summer dip — normal",
            "08": "Pre-back-to-school recovery starting",
        },
        "churn_signals": [
            "Students attending < 1x/week for 3+ weeks are at high dropout risk",
            "Trial conversion below 40% suggests onboarding or first-class experience issue",
            "Student count declining after January surge is normal — January baseline is inflated",
            "Kids program churn often follows school-year calendar — summer is structural, not a crisis",
        ],
        "playbook_context": (
            "Boutique fitness owners (martial arts, BJJ, CrossFit, dance, gymnastics, pilates, barre, boxing) "
            "run membership-based studios. Revenue is monthly membership fees. "
            "Key challenge: student churn — students stop attending then cancel. "
            "BJJ specifically is in hypergrowth (Joe Rogan + MMA mainstream). "
            "Key levers: 1-week free trial funnel, family package discounts, early-warning texts "
            "for absent students, belt/milestone ceremonies for retention, competition team as anchor. "
            "Software: Zen Planner, Jackrabbit, RainMaker, Pike13 — basic booking, no AI advisory."
        ),
    },
    "pet_care": {
        "display_name": "Pet Care",
        "keywords": ["grooming", "boarding", "daycare", "kennel", "dog", "cat", "pet", "puppy",
                     "doggy daycare", "dog grooming", "pet boarding", "mobile grooming"],
        "subtypes": {
            "grooming": "Dog grooming salon",
            "boarding": "Pet boarding / Kennel",
            "daycare": "Dog daycare",
            "mixed": "Mixed (grooming + boarding + daycare)",
            "mobile_grooming": "Mobile grooming",
        },
        "unit_label": "service",
        "unit_plural": "services",
        "software_systems": "Gingr, PetExec, or DaySmart Pet",
        "profile_fields": [
            {"key": "services_offered", "label": "Services offered", "type": "multiselect",
             "options": ["Grooming", "Boarding", "Daycare", "Training", "Nail trim only", "Mobile grooming"]},
            {"key": "daily_capacity", "label": "Pets served per day (capacity)", "type": "number"},
            {"key": "kennel_count", "label": "Number of kennels (if offering boarding)", "type": "number"},
            {"key": "grooming_stations", "label": "Number of grooming stations", "type": "number"},
            {"key": "repeat_visit_rate", "label": "Repeat visit rate — % of clients returning within 60 days", "type": "number"},
        ],
        "checkin_fields": ["revenue", "unique_pets_served", "new_pet_clients", "boarding_utilization_pct"],
        "key_metrics": ["revenue_per_service", "visit_frequency", "boarding_utilization", "grooming_vs_boarding_split"],
        "action_types": ["holiday_presell", "grooming_bundle", "daycare_membership", "birthday_package", "overdue_grooming_reminder"],
        "seasonal_peaks": ["11", "12", "07"],
        "seasonal_dips": ["01", "02", "09"],
        "seasonal_labels": {
            "11": "Pre-holiday boarding fill — sell boarding slots now",
            "12": "Holiday boarding peak",
            "07": "July 4th + summer vacation boarding",
            "01": "Post-holiday slow period — normal",
            "02": "Winter dip — normal", "09": "Summer boarding wind-down",
        },
        "churn_signals": [
            "Clients not returning within 60 days for grooming suggest scheduling friction or quality issue",
            "Boarding utilization dropping before major holidays means not pre-selling slots",
            "New pet client acquisition declining in spring/fall suggests low referral rate",
            "Grooming revenue flat while boarding grows suggests capacity constraint on grooming stations",
        ],
        "playbook_context": (
            "Pet care owners run grooming salons, boarding kennels, daycare, or mixed facilities. "
            "Revenue is service-based with strong repeat patterns (grooming every 6-8 weeks, "
            "boarding for vacations/holidays, daycare weekly). "
            "Key challenge: seasonal revenue volatility (holiday peaks, post-holiday dips). "
            "Key levers: pre-sell holiday boarding slots in October, grooming punch card bundles (5-groom), "
            "unlimited weekday daycare memberships, birthday packages, overdue grooming reminders. "
            "Software: Gingr, PetExec, DaySmart Pet — scheduling/POS only, no AI analytics."
        ),
    },
}

def get_vertical(business_type: str) -> str | None:
    """Return vertical key from business_type string, or None if unknown."""
    bt = (business_type or "").lower()
    for key, cfg in VERTICAL_CONFIG.items():
        if any(kw in bt for kw in cfg["keywords"]):
            return key
    return None

def get_subtype(business_type: str, vertical: str) -> str | None:
    """Return subtype key from business_type string within a vertical."""
    bt = (business_type or "").lower()
    subtypes = VERTICAL_CONFIG.get(vertical, {}).get("subtypes", {})
    for subtype_key, subtype_label in subtypes.items():
        if subtype_key.replace("_", " ") in bt or subtype_key in bt:
            return subtype_key
    return None
