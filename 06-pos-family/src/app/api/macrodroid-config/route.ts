import { NextRequest, NextResponse } from 'next/server';

/**
 * Generates a ready-to-import MacroDroid (.macro) configuration file
 * for Thai Bank Incoming Payment Notification -> Zero-Token POS Webhook.
 */
export async function GET(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  const secret = searchParams.get('secret') || process.env.WEBHOOK_SECRET || 'shop1234';
  const customWebhook = searchParams.get('webhook');

  const webhookUrl =
    customWebhook || 'https://zero-token-pos.vercel.app/api/webhook/bank-notification';

  const requestBodyJson = JSON.stringify({
    secret,
    title: '{not_title}',
    text: '{notification}',
    package: '{not_app_package}',
  });

  // Standard MacroDroid .macro JSON export structure (compatible with MacroDroid Import)
  const macroConfig = {
    macro: {
      m_GUID: -7284910293847162500,
      m_name: 'Zero-Token POS ดักจับเงินเข้าธนาคารกรุงเทพ',
      m_description:
        'ส่งแจ้งเตือนเงินเข้าจากแอปธนาคารกรุงเทพ (com.bangkokbank.mobilebanking และ com.bbl.mobilebanking) เข้าสู่ระบบ Zero-Token POS & Telegram อัตโนมัติ',
      m_category: 'POS ร้านค้า',
      m_enabled: true,
      m_excludeLog: false,
      m_triggerList: [
        {
          m_classType: 'NotificationTrigger',
          m_applicationNameList: [
            'Merchant Pro',
            'Bangkok Bank',
            'BualuangM',
            'K PLUS',
            'SCB EASY',
            'Krungthai NEXT',
            'KMA',
            'ttb touch',
            'MyMo',
            'LINE BK',
          ],
          m_packageNameList: [
            'com.bangkokbank.mcpro',
            'com.bangkokbank.merchantpro',
            'com.bangkokbank.mobilebanking',
            'com.bbl.mobilebanking',
            'com.kasikorn.retail.mbanking.wap',
            'com.scb.phone',
            'ktbcs.netbank',
            'com.krungsri.kma',
            'com.ttbbank.ttb.touch',
            'com.gsb.mymo',
            'com.linebk.app',
          ],
          m_textContent: '',
          m_exactMatch: false,
          m_excludes: false,
          m_ignoreOngoing: true,
          m_option: 0,
        },
      ],
      m_actionList: [
        {
          m_classType: 'HttpRequestAction',
          requestConfig: {
            urlToOpen: webhookUrl,
            requestType: 1, // 1 = POST
            contentType: 'application/json',
            contentBodyText: requestBodyJson,
            contentBodySource: 0,
            basicAuthEnabled: false,
            allowAnyCertificate: false,
            followRedirects: true,
            timeoutSeconds: 15,
            headerParams: [
              {
                paramName: 'Content-Type',
                paramValue: 'application/json',
              },
            ],
          },
        },
      ],
      m_constraintList: [],
    },
    macroExportVersion: 1,
    setupGuide: {
      webhookUrl,
      method: 'POST',
      contentType: 'application/json',
      jsonPayload: JSON.parse(requestBodyJson),
    },
  };

  return new NextResponse(JSON.stringify(macroConfig, null, 2), {
    status: 200,
    headers: {
      'Content-Type': 'application/octet-stream',
      'Content-Disposition': 'attachment; filename="ZeroTokenPOS_BankWebhook.macro"',
      'Cache-Control': 'no-store',
    },
  });
}
