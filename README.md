# SYNDROME-main
# SYN-DROME

서울여자대학교 종단형 PBL 2026S, 지도교수 박후린

## 목차

- 소개
- 배경
- 실험 구성
- 저장소 구조
- 시작하기
- 작업 원칙
- 팀원
- 참고문헌
- 라이선스

## 소개

프로비넌스 기반 침입 탐지 시스템(PIDS)은 성능이 대개 데이터셋별 단일 수치로 보고되며, 동일한 시스템을 재실행하더라도 결과가 크게 달라질 수 있다는 지적이 있습니다. 이에 본 프로젝트에서는 공개 프레임워크 PIDSMaker의 탐지 모델 VELOX와 ORTHRUS의 공격 경로 재구성 기법을 결합하고, 네 가지 실험을 통해 PIDS의 성능 재현성과 구현 신뢰성, 환경 변화에 대한 강건성을 검증하고자 합니다.

## 배경

- **ORTHRUS**는 의존성 분석으로 공격 경로를 재구성해 귀속 품질(QoA)이 높지만, 연산 비용이 커서 실시간 처리에 맞지 않습니다.
- **VELOX**는 Word2Vec과 선형 인코더만으로 가볍게 동작하지만, 공격 경로 재구성 기능이 제한적입니다.
- **PIDSMaker**는 두 방식을 포함한 PIDS를 같은 파이프라인 위에서 구성하고 평가하는 오픈소스 프레임워크입니다.

탐지 결과를 재구성 단계로 넘기는 흐름은 다음과 같습니다.

```
로그 → 프로버넌스 그래프 → VELOX 이상 탐지 → POI 전달 → Triage(ORTHRUS 재구성) → 공격 요약 그래프
```

연구 범위는 다음과 같이 정했습니다.

- 비교 기준은 PIDSMaker의 VELOX-main 브랜치 하나로 합니다.
- 데이터셋은 DARPA Transparent Computing E3와 E5를 사용합니다.

## 실험 구성

- **하이퍼파라미터 튜닝**: 후속 실험에서 공통으로 쓸 데이터셋별 하이퍼파라미터 설정 선정
    - 후보 파라미터: 학습률 (0.001 / 0.0001) , hid_dim
- **버그 수정**: VELOX + ORTHRUS 결합 중 발견한 코드 상 오류를 수정하고 전후 성능 비교
- **POI 인터페이스**: POI 전달 방식 (Binary, Top-K, Dynamic) 에 따른 성능 비교
- **교차 데이터셋 전이**: 호스트별 튜닝 설정을 서로 적용해 3×3 일반화 격차 측정

공통 사항은 다음과 같습니다.

- POI 인터페이스, 교차 데이터셋 전이 실험은 코드 상 오류를 모두 수정한 조건에서 진행합니다.
- 모든 실험은 5회 반복하고 평균과 표준편차를 함께 보고합니다.
- 평가 지표는 QoA, ADP, σ-ADP, Precision, Recall, F1, FPR, MCC, TP/FP입니다.

## 저장소 구조

실제 구조에 맞게 수정해서 사용합니다.

```
.
├── README.md
├── experiments/
│   ├── exp1_hparam-tuning/
|   │   ├── results/
|   │   ├── scipts/
│   ├── exp2_bug-ab/
|   │   ├── results/
|   │   ├── scipts/
│   ├── exp3_poi-interface/
|   |   ├── ...
│   ├── exp3-1_poi-triage/
|   |   ├── ...
│   ├── exp4_cross-transfer/
|   |   ├── ...
|   ├── exp5_concept-drift/
└── └──   ├── ...

```

## 시작하기

### 개발 환경

| 항목 | 내용 |
| --- | --- |
| OS | Ubuntu 22.04 (WSL2) |
| 컨테이너 | Docker, Docker Compose |
| DB | PostgreSQL (DARPA 데이터 적재) |
| ML | PyTorch, PyTorch Geometric |
| 프레임워크 | PIDSMaker (VELOX-main 브랜치) |
| 하이퍼파라미터 관리 | Weights & Biases |
| 언어 | Python 3.9 |

### 데이터셋

데이터셋은 용량과 라이선스 문제로 저장소에 포함하지 않습니다. 아래에서 직접 내려받아 PostgreSQL에 적재해야 합니다.

- DARPA Transparent Computing E3, E5
- ORTHRUS 연구진이 공개한 노드 수준 Ground Truth

### 실행

PIDSMaker 설치와 DB 적재 방법은 PIDSMaker 문서를 따릅니다. 

## 참고문헌

1. T. Bilot et al., "Sometimes Simpler is Better: A Comprehensive Analysis of State-of-the-Art Provenance-Based Intrusion Detection Systems," USENIX Security '25. (VELOX)
2. B. Jiang et al., "ORTHRUS: Achieving High Quality of Attribution in Provenance-based Intrusion Detection Systems," USENIX Security '25.
3. T. Bilot, B. Jiang, T. Pasquier, "PIDSMaker: Building and Evaluating Provenance-based Intrusion Detection Systems," arXiv:2601.22983, 2026.

## 라이선스

아직 정하지 않았습니다. PIDSMaker와 원 연구 코드의 라이선스를 확인한 뒤 결정합니다.

문의: 이예원 (ywell@swu.ac.kr)
