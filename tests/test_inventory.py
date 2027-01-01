import unittest, datetime as dt
from zoneinfo import ZoneInfo
from inventory import rows_shiki, rows_eplus
from collector import merge
JST=ZoneInfo('Asia/Tokyo')
NOW=dt.datetime(2027,1,1,10,tzinfo=JST)
URL='https://example.com/schedule'
class InventoryTests(unittest.TestCase):
    def test_shiki(self):
        html="""<table><tr><th colspan="3">2027年1月</th></tr><tr><th></th><th>昼</th><th>夜</th></tr>
        <tr><td>1金</td><td><img alt="◎">13:00</td><td>▽17:30</td></tr>
        <tr><td>2土</td><td>×13:00</td><td>●17:30</td></tr>
        <tr><td>3日</td><td>※13:00</td><td>休演</td></tr>
        <tr><td>4火</td><td>◎13:00</td><td></td></tr></table>
        <table><tr><th colspan="3">2月</th></tr><tr><th></th><th>昼</th><th>夜</th></tr><tr><td>1月</td><td>◎13:00</td><td></td></tr></table>"""
        data=rows_shiki(html,NOW.date(),NOW.isoformat(),URL)
        self.assertEqual([x['status'] for x in data],['available','limited','soldout','unknown','unknown'])
    def test_no_year(self):
        self.assertEqual(rows_shiki('<table><tr><td>1月</td></tr><tr><td></td><td>昼</td><td>夜</td></tr><tr><td>1金</td><td>◎13:00</td><td></td></tr></table>',NOW.date(),NOW.isoformat(),URL),[])
    def test_eplus(self):
        html='''<h3>2027/1/8(金) 開演：18:00～ (開場 17:30～) 日生劇場 （東京都）</h3>
        <h4>抽選プレオーダー受付</h4><p>受付中</p><h4>先着一般発売</h4>
        <p>受付期間:2026/9/25(金)11:00～2027/1/5(火)18:00</p><p>受付中</p>
        <h3>2027/1/9(土) 開演：18:00～ (開場 17:30～) 大阪劇場</h3>
        <h4>先着一般発売</h4><p>受付期間:2026/9/25(金)11:00～2027/1/5(火)18:00</p><p>受付中</p>'''
        found=rows_eplus(html,NOW,NOW.isoformat(),URL,'日生劇場')
        self.assertEqual(len(found),1);self.assertEqual(found[0]['status'],'on_sale')
        self.assertEqual(found[0]['time'],'18:00')
        self.assertEqual(rows_eplus(html,NOW.replace(day=6),NOW.isoformat(),URL,'日生劇場'),[])
    def test_merge(self):
        events=[]
        src=dict(id='inventory-test',mode='shiki_inventory',title='作品',venue='劇場',name='四季',genre='舞台',url=URL)
        session=dict(date=NOW.date().isoformat(),time='13:00',status='available',updated=NOW.isoformat(),channel='公式',url=URL)
        self.assertTrue(merge(events,dict(inventory=[session],event_id='test',source=src)))
        self.assertEqual(events[0]['id'],'test');self.assertEqual(events[0]['sessions'][0]['status'],'available')
if __name__=='__main__':unittest.main()
