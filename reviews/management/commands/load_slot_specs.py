from django.core.management.base import BaseCommand

from reviews import slots


class Command(BaseCommand):
    help = '서버 모델별 PCIe 슬롯 초안(제조사 사양서 기준)을 넣는다. 화면에서 고친 모델은 건드리지 않는다.'

    def add_arguments(self, parser):
        parser.add_argument('--overwrite', action='store_true', help='이미 있는 모델도 초안으로 덮어쓴다 (화면에서 고친 값이 사라짐)')

    def handle(self, *args, **opts):
        r = slots.load_defaults(overwrite=opts['overwrite'])
        self.stdout.write(f"추가 {len(r['added'])}개: {', '.join(r['added']) or '-'}")
        if r['updated']:
            self.stdout.write(f"새 초안으로 바꿈 {len(r['updated'])}개: {', '.join(r['updated'])}")
        if r['kept']:
            self.stdout.write(f"화면에서 고친 적이 있어 그대로 둠 {len(r['kept'])}개: {', '.join(r['kept'])}")
