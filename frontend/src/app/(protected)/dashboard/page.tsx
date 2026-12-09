import { redirect } from 'next/navigation'

import { customerHref } from '@/lib/active-customer'
import { getCurrentUser } from '@/lib/auth'
import { readActiveCustomerCookie } from '@/lib/active-customer.server'
import { fetchCustomerList } from '@/lib/customer-api'

/**
 * `/dashboard` heeft geen eigen inhoud meer: met een laatst gekozen klant naar diens klantdashboard,
 * anders (of als die klant niet meer bestaat) naar de klantenlijst.
 */
export default async function DashboardPage() {
  const user = await getCurrentUser()
  if (!user) {
    redirect('/login')
  }

  const activeCustomerId = await readActiveCustomerCookie()
  if (activeCustomerId) {
    const customers = await fetchCustomerList()
    if (customers.some((customer) => customer.id === activeCustomerId)) {
      redirect(customerHref('home', activeCustomerId))
    }
  }
  redirect('/dashboard/klanten')
}
