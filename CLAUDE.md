# pytest-waves 작업 안내

이 저장소에서 일할 때 따르는 절차다. Claude Code와 사람이 같은 절차를 따른다.

## 문서

* `README.md`: 공개 인터페이스. 설정 키, 마커, 옵션은 여기에만 적는다.
* `docs/design/pytest-waves-concept.md`: 지킬 규칙
* `docs/design/pytest-waves-architecture.md`: 규칙을 지키는 구성 요소와 hook, 기능 테스트 목록, 구현 순서
* `docs/design/pytest-waves-architecture-open-items.md`: 결정의 근거, 택하지 않은 길, 1차에서 뺀 것
* `docs/design/pytest-waves-architecture-review.md`: 2026-12-01 보강 후보 검토. 구현하면서 확인할 것이 6절에, 단계마다 확인한 것이 9절에 있다
* `docs/design/pytest-waves-architecture-plan.md`: 문서 작성 기록, 검증 방법, 공개 준비

## 구현할 때

* 코드는 `src/pytest_waves/`에, 테스트는 `tests/`에 둔다.
* 테스트 환경은 가상 환경에 만든다. `python -m venv .venv`로 만들어 켜고, `pip install -e . pytest-xdist`로 설치한 뒤 `python -m pytest`로 테스트를 돌린다. pytest-xdist가 없으면 테스트가 시작하지 않는다. 다른 판으로 돌리는 방법은 계획 문서 6장에 있다.
* 아키텍처 문서 7절의 순서로 한다. 단계마다 6절의 해당 테스트(7절의 표)를 먼저 쓰고, 그것이 통과해야 끝난다.
* 개념 문서나 확정한 결정에 근거가 없는 동작은 넣지 않는다. 필요하면 먼저 문서에서 정한다.
* 아키텍처 문서의 "소스 확인"은 실행으로 확인하지 않은 것이다. pytest-xdist가 설치된 환경에서 기능 테스트로 확인한다.
* 실행해 보니 "소스 확인"의 가정이 틀렸으면 멈추고 보고한다. 코드보다 문서를 먼저 고친다.
* 테스트가 구현의 변화를 알아채는지는 변이 점검으로 확인한다. `python tests/mutation_check.py`가 구현의 규칙을 하나씩 깨뜨린 사본으로 테스트를 돌린다. 단계의 테스트가 통과한 뒤에 돌리고, 알아채지 못한 변화가 나오면 테스트를 더한다. 코드를 고치면 스크립트의 목록도 맞춰 고친다. 전체는 30분쯤 걸리고, 이름의 낱말을 주면 골라 돌린다.

## 문서를 고칠 때

1. 고치기 전에 같은 내용을 적은 자리를 모두 찾는다(개념 문서, 아키텍처 문서, 미결 목록, README, 스크립트).
2. 고친 뒤 아래를 돌린다. 모두 통과해야 한다.
   * `python docs/design/check_docs.py`: 문서 사이의 참조와 인용
   * `python docs/design/verify_interface.py`: README의 줄 수, 공개 이름, 예. 설계 문서가 쓰는 이름
   * `python docs/design/verify_order_hook.py`: 순차 실행의 규칙
   * `python -m pytest`: README를 고쳤을 때. README의 예를 플러그인으로 돌리는 테스트가 있다
3. README는 80줄을 넘기지 않는다. 아키텍처 문서에는 줄 수 한도가 없고, 근거(개념 절이나 미결 목록 번호)가 있는 것만 적는다.
4. 번복한 결정과 택하지 않은 길은 지우지 않고 미결 목록에 남긴다.

새 절차(실행 순서, 스크립트, 검증 방법)가 생기면 문서에 적고 저장소에 둔다.
