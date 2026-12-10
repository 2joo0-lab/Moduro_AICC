"""중앙부처·지자체 복지서비스 SQLAlchemy ORM 모델 정의.

서비스 API 개발 인수인계서 규약에 따라 단수 파일명(`welfare.py`)으로 엔티티를 정의하며,
테이블명(`__tablename__`) → 컬럼(`Mapped`) 순서를 따른다.
"""

from __future__ import annotations

from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


# 중앙부처 복지서비스 목록 테이블 ORM 모델
class CentralWelfareList(Base):
    __tablename__ = "central_welfare_list"

    serv_id: Mapped[str] = mapped_column(Text, primary_key=True)
    serv_nm: Mapped[str] = mapped_column(Text, nullable=False)
    jur_mnof_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    jur_org_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    life_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    trgter_indvdl_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    intrs_thema_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    serv_dgst: Mapped[str | None] = mapped_column(Text, nullable=True)
    rprs_ctadr: Mapped[str | None] = mapped_column(Text, nullable=True)
    sprt_cyc_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    srv_pvsn_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    onap_psblt_yn: Mapped[str | None] = mapped_column(Text, nullable=True)
    serv_dtl_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    inq_num: Mapped[str | None] = mapped_column(Text, nullable=True)
    svcfrst_reg_ts: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail_status: Mapped[str | None] = mapped_column(Text, nullable=True)


# 중앙부처 복지서비스 상세 테이블 ORM 모델
class CentralWelfareDetail(Base):
    __tablename__ = "central_welfare_detail"

    serv_id: Mapped[str] = mapped_column(Text, primary_key=True)
    serv_nm: Mapped[str] = mapped_column(Text, nullable=False)
    jur_mnof_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    crtr_yr: Mapped[str | None] = mapped_column(Text, nullable=True)
    rprs_ctadr: Mapped[str | None] = mapped_column(Text, nullable=True)
    wlfare_info_outl_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    tgtr_dtl_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    slct_crit_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    alw_serv_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    sprt_cyc_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    srv_pvsn_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    life_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    trgter_indvdl_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    intrs_thema_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


# 지자체 복지서비스 목록 테이블 ORM 모델
class RegionalWelfareList(Base):
    __tablename__ = "regional_welfare_list"

    serv_id: Mapped[str] = mapped_column(Text, primary_key=True)
    serv_nm: Mapped[str] = mapped_column(Text, nullable=False)
    ctpv_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    sgg_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    biz_chr_dept_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    life_nm_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    trgter_indvdl_nm_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    intrs_thema_nm_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    serv_dgst: Mapped[str | None] = mapped_column(Text, nullable=True)
    aply_mtd_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    sprt_cyc_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    srv_pvsn_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    serv_dtl_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    inq_num: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_mod_ymd: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail_status: Mapped[str | None] = mapped_column(Text, nullable=True)


# 지자체 복지서비스 상세 테이블 ORM 모델
class RegionalWelfareDetail(Base):
    __tablename__ = "regional_welfare_detail"

    serv_id: Mapped[str] = mapped_column(Text, primary_key=True)
    serv_nm: Mapped[str] = mapped_column(Text, nullable=False)
    ctpv_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    sgg_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    biz_chr_dept_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    enfc_bgng_ymd: Mapped[str | None] = mapped_column(Text, nullable=True)
    enfc_end_ymd: Mapped[str | None] = mapped_column(Text, nullable=True)
    serv_dgst: Mapped[str | None] = mapped_column(Text, nullable=True)
    life_nm_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    trgter_indvdl_nm_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    intrs_thema_nm_array: Mapped[str | None] = mapped_column(Text, nullable=True)
    sprt_cyc_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    srv_pvsn_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    aply_mtd_nm: Mapped[str | None] = mapped_column(Text, nullable=True)
    sprt_trgt_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    slct_crit_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    alw_serv_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    aply_mtd_cn: Mapped[str | None] = mapped_column(Text, nullable=True)
    inq_num: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_mod_ymd: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
