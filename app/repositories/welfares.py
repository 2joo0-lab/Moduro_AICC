"""복지서비스 읽기 전용 Repository (`app/repositories/welfares.py`).

서비스 API 개발 인수인계서 규약에 따라 파일명은 복수형(`welfares.py`),
클래스명은 단수형(`WelfareRepository`)으로 작성하며,
`schema_check()` 스키마 검증과 `self.db.read()` + ORM `Session` 읽기 전용 조회를 수행한다.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import Integer, case, cast, func, inspect, or_, select
from sqlalchemy.orm import Session

from app.models.welfare import (
    CentralWelfareDetail,
    CentralWelfareList,
    RegionalWelfareDetail,
    RegionalWelfareList,
)

if TYPE_CHECKING:
    from app.db.connection import Database

WELFARE_MODELS = (
    CentralWelfareList,
    CentralWelfareDetail,
    RegionalWelfareList,
    RegionalWelfareDetail,
)


# 복지서비스 4개 ORM 테이블의 존재·컬럼·NULL 허용·PK 일치 여부 검증
def schema_check(db: Database) -> dict[str, Any]:
    with db.engine.connect() as connection:
        inspector = inspect(connection)
        checked_tables: list[str] = []
        for model in WELFARE_MODELS:
            expected = model.__table__
            if not inspector.has_table(expected.name, schema=expected.schema):
                raise RuntimeError(f"복지 테이블이 없습니다. {expected.fullname}")

            actual_columns = {
                col["name"]: col
                for col in inspector.get_columns(expected.name, schema=expected.schema)
            }
            errors: list[str] = []
            for column in expected.columns:
                actual = actual_columns.get(column.name)
                if actual is None:
                    errors.append(f"{expected.name}.{column.name} 컬럼 누락")
                    continue
                if actual["nullable"] != column.nullable:
                    errors.append(f"{expected.name}.{column.name} NULL 허용 여부 불일치")

            actual_pk = (
                inspector.get_pk_constraint(expected.name, schema=expected.schema).get(
                    "constrained_columns"
                )
                or []
            )
            expected_pk = list(expected.primary_key.columns.keys())
            if expected_pk != actual_pk:
                errors.append(f"{expected.name} 기본 키 불일치")
            if errors:
                raise RuntimeError(", ".join(errors))
            checked_tables.append(expected.name)
        return {"tables": checked_tables, "status": "ok"}


# 중앙·지자체 복지서비스 읽기 전용 DB 통신 Repository
class WelfareRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # 복지 도메인 테이블 스키마 무결성 검증
    def check_schema(self) -> dict[str, Any]:
        return schema_check(self.db)

    # 중앙부처 복지 목록·상세 ORM 읽기 전용 조회
    def search_central(
        self,
        *,
        tokens: list[str],
        life_kw: str,
        hh_kw: str,
        theme_kw: str,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        c_list = CentralWelfareList
        c_dtl = CentralWelfareDetail
        t0 = f"%{tokens[0]}%" if len(tokens) > 0 else ""
        t1 = f"%{tokens[1]}%" if len(tokens) > 1 else ""
        life_pat = f"%{life_kw}%" if life_kw else ""
        hh_pat = f"%{hh_kw}%" if hh_kw else ""
        theme_pat = f"%{theme_kw}%" if theme_kw else ""

        score_terms = []
        where_terms = []
        if t0:
            score_terms.append(case((c_list.serv_nm.ilike(t0), 60), else_=0))
            score_terms.append(case((func.coalesce(c_list.serv_dgst, "").ilike(t0), 20), else_=0))
            where_terms.append(c_list.serv_nm.ilike(t0))
            where_terms.append(func.coalesce(c_list.serv_dgst, "").ilike(t0))
        if t1:
            score_terms.append(case((c_list.serv_nm.ilike(t1), 40), else_=0))
            where_terms.append(c_list.serv_nm.ilike(t1))
            where_terms.append(func.coalesce(c_list.serv_dgst, "").ilike(t1))
        if life_pat:
            score_terms.append(case((func.coalesce(c_list.life_array, "").ilike(life_pat), 15), else_=0))
            where_terms.append(func.coalesce(c_list.life_array, "").ilike(life_pat))
        if hh_pat:
            score_terms.append(case((func.coalesce(c_list.trgter_indvdl_array, "").ilike(hh_pat), 12), else_=0))
        if theme_pat:
            score_terms.append(case((func.coalesce(c_list.intrs_thema_array, "").ilike(theme_pat), 15), else_=0))
            where_terms.append(func.coalesce(c_list.intrs_thema_array, "").ilike(theme_pat))

        if not where_terms:
            return []

        score_expr = sum(score_terms) if score_terms else cast(0, Integer)
        inq_order = cast(func.coalesce(func.nullif(c_list.inq_num, ""), "0"), Integer)

        query = (
            select(
                c_list.serv_id,
                c_list.serv_nm,
                c_list.jur_mnof_nm,
                func.coalesce(c_dtl.rprs_ctadr, c_list.rprs_ctadr).label("contact"),
                func.coalesce(c_dtl.wlfare_info_outl_cn, c_list.serv_dgst).label("summary"),
                c_dtl.tgtr_dtl_cn.label("target_detail"),
                c_dtl.slct_crit_cn.label("criteria"),
                c_dtl.alw_serv_cn.label("benefit"),
                c_dtl.detail.label("extra_detail"),
                score_expr.label("score"),
            )
            .outerjoin(c_dtl, c_list.serv_id == c_dtl.serv_id)
            .where(or_(*where_terms))
            .order_by(score_expr.desc(), inq_order.desc())
            .limit(limit)
        )

        with self.db.read() as conn:
            with Session(bind=conn) as session:
                rows = session.execute(query).mappings().all()
                return [dict(r) for r in rows if int(r["score"] or 0) > 0]

    # 지자체 복지 목록·상세 ORM 읽기 전용 조회 (원칙 5: 지정 지역 외 타 지자체 혼입 차단)
    def search_regional(
        self,
        *,
        sido: str,
        sgg: str,
        allowed_sggs: tuple[str, ...] = (),
        excluded_sggs: tuple[str, ...] = (),
        tokens: list[str],
        life_kw: str,
        hh_kw: str,
        theme_kw: str,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        r_list = RegionalWelfareList
        r_dtl = RegionalWelfareDetail
        t0 = f"%{tokens[0]}%" if len(tokens) > 0 else ""
        t1 = f"%{tokens[1]}%" if len(tokens) > 1 else ""
        life_pat = f"%{life_kw}%" if life_kw else ""
        hh_pat = f"%{hh_kw}%" if hh_kw else ""
        theme_pat = f"%{theme_kw}%" if theme_kw else ""

        score_terms = []
        where_terms = []
        if sgg:
            score_terms.append(case((r_list.sgg_nm == sgg, 25), else_=0))
        if t0:
            score_terms.append(case((r_list.serv_nm.ilike(t0), 60), else_=0))
            score_terms.append(case((func.coalesce(r_list.serv_dgst, "").ilike(t0), 20), else_=0))
            where_terms.append(r_list.serv_nm.ilike(t0))
            where_terms.append(func.coalesce(r_list.serv_dgst, "").ilike(t0))
        if t1:
            score_terms.append(case((r_list.serv_nm.ilike(t1), 40), else_=0))
            where_terms.append(r_list.serv_nm.ilike(t1))
            where_terms.append(func.coalesce(r_list.serv_dgst, "").ilike(t1))
        if life_pat:
            score_terms.append(case((func.coalesce(r_list.life_nm_array, "").ilike(life_pat), 15), else_=0))
            where_terms.append(func.coalesce(r_list.life_nm_array, "").ilike(life_pat))
        if hh_pat:
            score_terms.append(case((func.coalesce(r_list.trgter_indvdl_nm_array, "").ilike(hh_pat), 12), else_=0))
        if theme_pat:
            score_terms.append(case((func.coalesce(r_list.intrs_thema_nm_array, "").ilike(theme_pat), 15), else_=0))
            where_terms.append(func.coalesce(r_list.intrs_thema_nm_array, "").ilike(theme_pat))

        if not where_terms:
            return []

        score_expr = sum(score_terms) if score_terms else cast(0, Integer)
        inq_order = cast(func.coalesce(func.nullif(r_list.inq_num, ""), "0"), Integer)

        filters = [or_(*where_terms)]
        if sido:
            filters.append(r_list.ctpv_nm == sido)
        if sgg:
            filters.append(or_(r_list.sgg_nm == sgg, r_list.sgg_nm.is_(None), r_list.sgg_nm == ""))
        elif allowed_sggs:
            filters.append(or_(r_list.sgg_nm.in_(allowed_sggs), r_list.sgg_nm.is_(None), r_list.sgg_nm == ""))
        elif excluded_sggs:
            filters.append(or_(r_list.sgg_nm.notin_(excluded_sggs), r_list.sgg_nm.is_(None), r_list.sgg_nm == ""))

        query = (
            select(
                r_list.serv_id,
                r_list.serv_nm,
                r_list.ctpv_nm,
                r_list.sgg_nm,
                r_list.biz_chr_dept_nm,
                r_list.serv_dgst.label("summary"),
                r_dtl.sprt_trgt_cn.label("target_detail"),
                r_dtl.slct_crit_cn.label("criteria"),
                r_dtl.alw_serv_cn.label("benefit"),
                func.coalesce(r_dtl.aply_mtd_cn, r_list.aply_mtd_nm).label("apply_guide"),
                r_dtl.detail.label("extra_detail"),
                score_expr.label("score"),
            )
            .outerjoin(r_dtl, r_list.serv_id == r_dtl.serv_id)
            .where(*filters)
            .order_by(score_expr.desc(), inq_order.desc())
            .limit(limit)
        )

        with self.db.read() as conn:
            with Session(bind=conn) as session:
                rows = session.execute(query).mappings().all()
                return [dict(r) for r in rows if int(r["score"] or 0) > 0]
