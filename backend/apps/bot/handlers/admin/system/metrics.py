from aiogram import Router, types
from aiogram.filters import Command
from django.utils.translation import gettext as _
from django.utils.translation import override
from asgiref.sync import sync_to_async
from django.db.models import Sum, Count, Q
from django.utils import timezone
from apps.bot.utils.user import is_admin
import datetime

router = Router()

def collect_metrics():
    from apps.orders.models import Order
    from apps.orders.constants import OrderStatus
    from apps.users.models import User
    from apps.orders.models import RewardEvent
    
    today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    
    # Revenue (Orders completed today)
    today_orders = Order.objects.filter(
        status=OrderStatus.COMPLETED,
        updated_at__gte=today,
        is_reward_payout=False
    )
    
    # Using python list sum since total is a property iterating over lines
    today_revenue = sum(o.total for o in today_orders)
    orders_count = today_orders.count()
    
    # Profit Est (Gross margin approximation for MVP, e.g., 30%)
    profit_est = float(today_revenue) * 0.30
    
    # New Users
    new_users = User.objects.filter(date_joined__gte=today).count()
    
    # Claimed Rewards
    claimed_rewards = RewardEvent.objects.filter(
        status='claimed',
        order__updated_at__gte=today
    ).aggregate(total=Sum('stars_amount'))['total'] or 0
    
    return {
        'revenue': today_revenue,
        'profit': profit_est,
        'orders': orders_count,
        'users': new_users,
        'claimed': claimed_rewards
    }

@router.message(Command("metrics"))
async def cmd_metrics(message: types.Message, lang: str = 'en'):
    if not await is_admin(message.from_user.id):
        return
        
    with override(lang):
        try:
            metrics = await sync_to_async(collect_metrics)()
            
            msg = _("📊 <b>Executive Metrics (Today)</b>\n\n")
            msg += _("💰 <b>Revenue:</b> %(revenue).2f UZS\n") % {"revenue": metrics['revenue']}
            msg += _("📈 <b>Profit Est:</b> %(profit).2f UZS\n") % {"profit": metrics['profit']}
            msg += _("📦 <b>Orders:</b> %(orders)d\n") % {"orders": metrics['orders']}
            msg += _("👥 <b>New Users:</b> %(users)d\n") % {"users": metrics['users']}
            msg += _("🎁 <b>Claimed Rewards:</b> %(claimed)d stars\n") % {"claimed": metrics['claimed']}
            
            await message.answer(msg, parse_mode="HTML")
        except Exception as e:
            await message.answer(f"❌ Error fetching metrics: {str(e)}")
