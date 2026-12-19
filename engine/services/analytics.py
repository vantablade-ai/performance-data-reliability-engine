from collections import Counter, defaultdict
from math import fsum

from engine.models import MeasurementView, Provenance, Quality, Summary
from engine.repository import Repository


class Analytics:
    def __init__(self, repository: Repository):
        self.repository = repository

    def snapshot(self, tenant, session):
        with self.repository.connection() as db:
            found = db.execute(
                "SELECT * FROM sessions WHERE tenant=? AND session=?", (tenant, session)
            ).fetchone()
            if not found:
                raise LookupError("unknown_session")
            records = self.repository.current(db, tenant, session)
            authorities = {
                r["metric"]: (r["provider"], r["device"], r["protocol"])
                for r in db.execute(
                    "SELECT * FROM authorities WHERE tenant=? AND session=?", (tenant, session)
                )
            }
            return dict(found), records, authorities

    @staticmethod
    def views(records, authorities):
        result = []
        for record in records:
            s = record.source
            if s.deleted:
                continue
            for m in s.measurements:
                authority = authorities.get(m.metric)
                authoritative = authority == (s.provider, s.device, s.protocol)
                result.append(
                    MeasurementView(
                        provider=s.provider,
                        record=s.record,
                        revision=s.revision,
                        device=s.device,
                        protocol=s.protocol,
                        timestamp=s.timestamp,
                        measurement=m,
                        authoritative=authoritative,
                        exclusion_reason=None
                        if authoritative
                        else "no_authority"
                        if authority is None
                        else "authority_mismatch",
                    )
                )
        return result

    def measurements(self, tenant, session):
        _, records, authorities = self.snapshot(tenant, session)
        return self.views(records, authorities)

    def summary(self, tenant, session):
        metadata, records, authorities = self.snapshot(tenant, session)
        views = self.views(records, authorities)
        counts = Counter(v.measurement.quality.value for v in views if v.authoritative)
        values = defaultdict(list)
        refs = defaultdict(list)
        volume, complete, incomplete = [], 0, 0
        for v in views:
            if v.authoritative and v.measurement.quality == Quality.MEASURED:
                values[v.measurement.metric].append(v.measurement.value)
                refs[v.measurement.metric].append(
                    Provenance(
                        **v.model_dump(
                            include={"provider", "record", "revision", "device", "protocol"}
                        )
                    )
                )
        sets = defaultdict(dict)
        for view in views:
            if view.authoritative and view.measurement.metric in {"external_load", "repetitions"}:
                sets[(view.provider, view.record)][view.measurement.metric] = view
        for record in records:
            s = record.source
            pair = sets[(s.provider, s.record)]
            if not pair:
                continue
            if len(pair) == 2 and all(
                v.measurement.quality == Quality.MEASURED for v in pair.values()
            ):
                volume.append(
                    pair["external_load"].measurement.value * pair["repetitions"].measurement.value
                )
                refs["volume_load"].append(
                    Provenance(
                        provider=s.provider,
                        record=s.record,
                        revision=s.revision,
                        device=s.device,
                        protocol=s.protocol,
                    )
                )
                complete += 1
            else:
                incomplete += 1

        def mean(key):
            samples = values[key]
            return round(fsum(samples) / len(samples), 9) if samples else None

        duration = max(values["duration"], default=None)
        # For max duration only the winning samples support the output.
        refs["duration"] = [
            ref
            for ref, value in zip(refs["duration"], values["duration"], strict=True)
            if value == duration
        ]
        peak = max(values["bar_velocity"], default=None)
        refs["peak_bar_velocity"] = [
            ref
            for ref, value in zip(refs["bar_velocity"], values["bar_velocity"], strict=True)
            if value == peak
        ]
        refs["mean_bar_velocity"] = refs.pop("bar_velocity")
        refs["average_power"] = refs.pop("power", [])
        refs["quality_summary"] = [
            Provenance(
                **record.source.model_dump(
                    include={"provider", "record", "revision", "device", "protocol"}
                )
            )
            for record in records
            if not record.source.deleted
        ]
        denominator = sum(counts.values())
        return Summary(
            tenant=tenant,
            athlete=metadata["athlete"],
            session=session,
            volume_load_kg_reps=round(fsum(volume), 9) if volume else None,
            mean_bar_velocity_m_s=mean("bar_velocity"),
            peak_bar_velocity_m_s=peak,
            average_power_w=mean("power"),
            duration_s=duration,
            quality_counts={q.value: counts[q.value] for q in Quality},
            completeness=round((counts["measured"] + counts["estimated"]) / denominator, 9)
            if denominator
            else None,
            measured_fraction=round(counts["measured"] / denominator, 9) if denominator else None,
            excluded_measurements=sum(not v.authoritative for v in views),
            volume_sets_included=complete,
            volume_sets_incomplete=incomplete,
            provenance=dict(refs),
        )
