from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render
from django.utils import timezone
from django.db.models import Sum
from apps.orders.models import Order, RewardEvent
from apps.orders.constants import OrderStatus
from apps.users.models import User

@staff_member_required
def metrics_dashboard(request):
    today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    
    # 1. Today Revenue & Profit
    today_orders = Order.objects.filter(
        status=OrderStatus.COMPLETED,
        updated_at__gte=today,
        is_reward_payout=False
    )
    today_revenue = sum(o.total for o in today_orders)
    profit_est = float(today_revenue) * 0.30
    
    # 2. Orders Today
    orders_count = today_orders.count()
    failed_payouts = Order.objects.filter(status=OrderStatus.FAILED).count()
    pending_payouts = Order.objects.filter(status=OrderStatus.PENDING, is_reward_payout=True).count()
    
    # 3. New Users
    new_users = User.objects.filter(date_joined__gte=today).count()
    total_users = User.objects.count()
    
    # 4. Claimed Rewards
    claimed_today = RewardEvent.objects.filter(
        status='claimed',
        order__updated_at__gte=today
    ).aggregate(total=Sum('stars_amount'))['total'] or 0
    
    # Render template with context
    context = {
        'title': 'Metrics Dashboard',
        'metrics': {
            'today_revenue': today_revenue,
            'profit_est': profit_est,
            'orders_today': orders_count,
            'failed_orders': failed_payouts,
            'pending_payouts': pending_payouts,
            'new_users': new_users,
            'total_users': total_users,
            'claimed_today': claimed_today,
        }
    }
    
    return render(request, 'admin/metrics_dashboard.html', context)
