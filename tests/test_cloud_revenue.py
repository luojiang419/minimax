"""到账收入、积分包真实成本、日期边界和只读权限。"""
from datetime import datetime, timezone
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select
from cloud_service.db import Audit, RechargeOrder, User, Wallet, WalletEntry
from cloud_service.revenue import pool_snapshot
from cloud_service.upstream import Upstream
from tests import test_cloud_service as base


def packages():
    return {'total': 4, 'items': [
        {'code':'paid_a','name':'标准包','status':'active','total_points':1000,'remaining_points':400,
         'reserved_points':100,'available_points':300,'total_price':1000},
        {'code':'paid_b','name':'优惠包','status':'active','total_points':2000,'remaining_points':1500,
         'reserved_points':0,'available_points':1500,'total_price':1000},
        {'code':'points_free_300','name':'免费包','status':'exhausted','total_points':300,'remaining_points':0,
         'reserved_points':0,'available_points':0},
        {'code':'pending','name':'未付款','status':'pending','total_points':1000,'remaining_points':1000,
         'reserved_points':0,'available_points':0,'total_price':99999}]}


class RevenueTest(unittest.TestCase):
    setUp=base.CloudServiceTest.setUp
    tearDown=base.CloudServiceTest.tearDown
    _login=base.CloudServiceTest._login

    def seed(self):
        user_id=self.client.get('/me',headers=self.user).json()['id']
        with self.app.state.sessions() as session:
            for index,(amount,points,state,stamp) in enumerate([
                (990,500,'confirmed','2026-10-19T16:00:00+00:00'),
                (1000,500,'confirmed','2026-10-19T15:59:59+00:00'),
                (99999,10000,'pending_review','2026-10-20T01:00:00+00:00'),
                (500,250,'unpaid','2026-10-20T01:00:00+00:00')]):
                at=datetime.fromisoformat(stamp)
                session.add(RechargeOrder(id=str(uuid4()),user_id=user_id,request_key=str(uuid4()),
                    amount_cents=amount,points=points,status=state,method='wechat',created_at=at,
                    reviewed_at=at if state=='confirmed' else None))
            session.add_all([
                WalletEntry(id=str(uuid4()),user_id=user_id,kind='gift',source_id=str(uuid4()),available_delta=100,reserved_delta=0),
                WalletEntry(id=str(uuid4()),user_id=user_id,kind='settle',source_id=str(uuid4()),available_delta=20,reserved_delta=-100)])
            session.get(Wallet,user_id).available=20
            session.commit()
        return user_id

    def test_confirmed_income_timezone_pagination_and_cost_are_independent(self):
        self.seed()
        with patch.object(self.app.state.upstream,'point_packages',return_value=packages()):
            response=self.client.get('/admin/revenue?start_date=2026-10-20&end_date=2026-10-20',headers=self.admin)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.headers['cache-control'],'no-store')
            data=response.json()
            self.assertEqual(data['totals']['recharge_cents'],1990)
            self.assertEqual(data['totals']['recharge_points'],1000)
            self.assertEqual(data['totals']['gift_points'],100)
            self.assertEqual(data['totals']['user_consumed_points'],80)
            self.assertEqual(data['pool']['consumed_points'],1400)
            self.assertEqual(data['pool']['reserved_points'],100)
            self.assertEqual(data['pool']['consumed_cost_cents'],850)
            self.assertEqual(data['pool']['purchase_cents'],2000)
            self.assertEqual(data['totals']['profit_cents'],1140)
            self.assertEqual(data['totals']['cash_net_cents'],-10)
            self.assertEqual(data['period']['recharge_cents'],990)
            self.assertEqual(data['details']['total'],1)
            self.assertEqual(data['details']['items'][0]['points'],500)
            self.assertEqual(datetime.fromisoformat(data['details']['items'][0]['paid_at']),
                             datetime(2026,10,19,16,tzinfo=timezone.utc))
            self.assertEqual(len(data['trend']['items']),7)
            self.assertEqual(data['trend']['items'][-1]['recharge_cents'],990)
            self.assertEqual(data['trend']['items'][-2]['recharge_cents'],1000)
            self.assertTrue(all(day['recharge_cents']==0 for day in data['trend']['items'][:-2]))
            page=self.client.get('/admin/revenue?start_date=2026-10-19&end_date=2026-10-20&limit=1&offset=1',headers=self.admin).json()
            self.assertEqual(page['details']['total'],2)
            self.assertEqual(page['details']['items'][0]['amount_cents'],1000)
            self.assertEqual(self.client.get('/admin/revenue?q=%25',headers=self.admin).json()['details']['total'],0)

    def test_report_is_read_only_and_requires_admin(self):
        self.seed()
        def state():
            with self.app.state.sessions() as s:
                return ([(u.id,u.password_hash,u.active,u.auth_version) for u in s.scalars(select(User).order_by(User.id))],
                        [(w.user_id,w.available,w.reserved) for w in s.scalars(select(Wallet).order_by(Wallet.user_id))],
                        s.query(RechargeOrder).count(),s.query(WalletEntry).count(),s.query(Audit).count())
        before=state()
        self.assertEqual(self.client.get('/admin/revenue').status_code,401)
        self.assertEqual(self.client.get('/admin/revenue',headers=self.user).status_code,403)
        with patch.object(self.app.state.upstream,'point_packages',return_value=packages()):
            self.assertEqual(self.client.get('/admin/revenue',headers=self.admin).status_code,200)
        self.assertEqual(before,state())

    def test_invalid_dates_ranges_and_pagination_are_rejected(self):
        for query in ['start_date=invalid','start_date=2026-10-21&end_date=2026-10-20',
                      'start_date=2020-01-01&end_date=2026-01-01','offset=-1','limit=0','limit=51']:
            self.assertEqual(self.client.get('/admin/revenue?'+query,headers=self.admin).status_code,422,query)

    def test_upstream_failure_keeps_local_income_without_inventing_profit(self):
        self.seed()
        with patch.object(self.app.state.upstream,'point_packages',side_effect=RuntimeError('offline')):
            response=self.client.get('/admin/revenue',headers=self.admin)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['totals']['recharge_cents'],1990)
        self.assertIsNone(response.json()['totals']['profit_cents'])
        self.assertFalse(response.json()['pool']['available'])

    def test_missing_paid_price_is_unknown_while_free_package_is_zero(self):
        payload=packages();del payload['items'][0]['total_price']
        result=pool_snapshot(payload)
        self.assertEqual(result['missing_price_count'],1)
        self.assertIsNone(result['consumed_cost_cents'])
        self.assertIsNone(result['purchase_cents'])
        self.assertEqual(result['packages'][2]['consumed_cost_cents'],0)

    def test_decimal_points_reservations_expiry_and_aggregate_rounding(self):
        item={'code':'paid','status':'expired','total_points':3,'remaining_points':2,
              'reserved_points':0,'available_points':0,'total_price':1}
        result=pool_snapshot({'items':[deepcopy(item) for _ in range(3)]})
        self.assertEqual(result['consumed_cost_cents'],1)
        self.assertEqual(result['remaining_points'],6)
        item.update(status='active',remaining_points=2.67,reserved_points=.33,available_points=2.34,total_price=300)
        result=pool_snapshot({'items':[item]})
        self.assertEqual(result['consumed_points'],.33)
        self.assertEqual(result['consumed_cost_cents'],33)

    def test_invalid_provider_numbers_are_rejected(self):
        for field,value in [('remaining_points',1001),('remaining_points',-1),('remaining_points',float('nan')),
                            ('reserved_points',500),('total_price',True),('total_points',0)]:
            payload=packages();payload['items'][0][field]=value
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):pool_snapshot(payload)


class PackageCacheTest(unittest.TestCase):
    def test_real_packages_cached_independently_from_mock_generation(self):
        upstream=Upstream('test-key','mock',1000,'real')
        with patch.object(upstream,'_request',return_value=packages()) as request,patch('cloud_service.upstream.monotonic',return_value=100):
            first=upstream.point_packages();first['items'][0]['total_price']=99999
            with ThreadPoolExecutor(4) as pool:
                results=list(pool.map(lambda _:upstream.point_packages(),range(4)))
            self.assertTrue(all(r['items'][0]['total_price']==1000 for r in results))
            self.assertEqual(request.call_count,1)
            self.assertIn('task_id',upstream.submit({'resolution':'480P','duration':4}))
            self.assertEqual(request.call_count,1)
        with patch.object(upstream,'_request',return_value={'total':2,'items':[]}),patch('cloud_service.upstream.monotonic',return_value=131):
            with self.assertRaises(RuntimeError):upstream.point_packages()


if __name__=='__main__':unittest.main()
