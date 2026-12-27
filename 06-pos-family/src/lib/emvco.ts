import generatePayload from 'promptpay-qr';

/**
 * Calculate CRC-16/CCITT-FALSE (Polynomial: 0x1021, Initial: 0xFFFF, No reflection, Final XOR: 0x0000)
 * Standard checksum used in EMVCo QR Codes (Tag 63).
 */
export function crc16(data: string): string {
  let crc = 0xffff;
  for (let i = 0; i < data.length; i++) {
    crc ^= data.charCodeAt(i) << 8;
    for (let j = 0; j < 8; j++) {
      if ((crc & 0x8000) !== 0) {
        crc = ((crc << 1) ^ 0x1021) & 0xffff;
      } else {
        crc = (crc << 1) & 0xffff;
      }
    }
  }
  return crc.toString(16).toUpperCase().padStart(4, '0');
}

/**
 * Check if the input string is a valid EMVCo QR payload (starts with 000201).
 */
export function isEmvcoPayload(target?: string | null): boolean {
  if (!target) return false;
  const trimmed = target.trim();
  return trimmed.startsWith('000201') && trimmed.length >= 20;
}

export interface EmvcoTag {
  tag: string;
  length: number;
  value: string;
}

/**
 * Parse top-level TLV tags of an EMVCo QR string.
 */
export function parseEmvcoTags(rawPayload: string): EmvcoTag[] {
  const tags: EmvcoTag[] = [];
  const trimmed = rawPayload.trim();
  let i = 0;

  while (i < trimmed.length) {
    if (i + 4 > trimmed.length) break;
    const tag = trimmed.substring(i, i + 2);
    const length = parseInt(trimmed.substring(i + 2, i + 4), 10);
    if (isNaN(length) || i + 4 + length > trimmed.length) break;
    const value = trimmed.substring(i + 4, i + 4 + length);
    i += 4 + length;

    // Tag 63 is the CRC Checksum, stopping here to allow recalculation
    if (tag === '63') break;
    tags.push({ tag, length, value });
  }

  return tags;
}

/**
 * Convert Bangkok Bank (or any EMVCo PromptPay) raw QR payload into Dynamic QR
 * by setting Tag 01 to '12' (Dynamic), injecting Tag 54 (Amount), and recalculating CRC16 (Tag 63).
 *
 * If amount <= 0 or not provided, returns Static QR (Tag 01 = '11', no Tag 54).
 */
export function convertEmvcoToDynamic(
  rawPayload: string,
  amount?: number | null
): string {
  if (!isEmvcoPayload(rawPayload)) return rawPayload;

  const tags = parseEmvcoTags(rawPayload);
  const hasAmount = typeof amount === 'number' && !isNaN(amount) && amount > 0;

  // 1. Tag 01: Point of Initiation Method ('11' = Static, '12' = Dynamic)
  const tag01 = tags.find((t) => t.tag === '01');
  if (tag01) {
    tag01.value = hasAmount ? '12' : '11';
    tag01.length = tag01.value.length;
  } else {
    tags.unshift({
      tag: '01',
      length: 2,
      value: hasAmount ? '12' : '11',
    });
  }

  // 2. Tag 54: Transaction Amount (e.g. 150.00)
  const tag54Index = tags.findIndex((t) => t.tag === '54');

  if (hasAmount && amount !== null && amount !== undefined) {
    const amountStr = amount.toFixed(2);
    const newTag54: EmvcoTag = {
      tag: '54',
      length: amountStr.length,
      value: amountStr,
    };

    if (tag54Index >= 0) {
      tags[tag54Index] = newTag54;
    } else {
      // Per EMVCo specs, insert before Tag 58 (Country code) or Tag 59/60/62
      const tag58Index = tags.findIndex((t) => t.tag === '58');
      if (tag58Index >= 0) {
        tags.splice(tag58Index, 0, newTag54);
      } else {
        tags.push(newTag54);
      }
    }
  } else {
    // In Static mode, remove Tag 54 if present
    if (tag54Index >= 0) {
      tags.splice(tag54Index, 1);
    }
  }

  // 3. Assemble full TLV string without CRC
  let rawWithoutCrc = '';
  for (const t of tags) {
    const lenStr = t.value.length.toString().padStart(2, '0');
    rawWithoutCrc += `${t.tag}${lenStr}${t.value}`;
  }

  // Add Tag 63 with length 04
  rawWithoutCrc += '6304';

  // 4. Calculate new CRC16
  const newCrc = crc16(rawWithoutCrc);
  return `${rawWithoutCrc}${newCrc}`;
}

/**
 * Universal POS QR Payload Generator:
 * - If target is EMVCo payload (e.g. raw QR from Bangkok Bank): transforms to Dynamic/Static EMVCo QR
 * - If target is standard Phone (10 digits) or Citizen ID (13 digits) or e-Wallet (15 digits): uses promptpay-qr library
 */
export function generatePosQrPayload(
  target: string,
  amount?: number | null
): string {
  if (!target) {
    return generatePayload('0812345678', {});
  }

  const trimmed = target.trim();

  // If EMVCo QR string from Bangkok Bank
  if (isEmvcoPayload(trimmed)) {
    return convertEmvcoToDynamic(trimmed, amount);
  }

  // Standard PromptPay ID (Phone / ID Card / e-Wallet)
  const cleanId = trimmed.replace(/[^0-9]/g, '');
  const hasAmount = typeof amount === 'number' && !isNaN(amount) && amount > 0;

  try {
    if (hasAmount && amount) {
      return generatePayload(cleanId, { amount: Number(amount) });
    }
    return generatePayload(cleanId, {});
  } catch {
    return generatePayload('0812345678', {});
  }
}

/**
 * Format PromptPay identifier for clean & safe display in UI
 */
export function formatPromptPayDisplay(target?: string | null): string {
  if (!target) return 'พร้อมเพย์';
  const trimmed = target.trim();

  if (isEmvcoPayload(trimmed)) {
    // Extract Biller / Merchant info if possible
    if (trimmed.includes('006000003441756')) {
      return 'QR ร้านค้า Merchant Pro (รหัส 3441756)';
    }
    if (trimmed.includes('1160101952560')) {
      return 'QR พร้อมเพย์ ธ.กรุงเทพ (1160101952560)';
    }
    return 'QR ร้านค้า ธนาคารกรุงเทพ (EMVCo ปลอดภัย)';
  }

  const cleanNum = trimmed.replace(/[^0-9]/g, '');
  if (cleanNum.length === 10) {
    return `${cleanNum.slice(0, 3)}-${cleanNum.slice(3, 6)}-${cleanNum.slice(6)}`;
  }
  if (cleanNum.length === 13) {
    return `${cleanNum.slice(0, 1)}-${cleanNum.slice(1, 5)}-${cleanNum.slice(5, 10)}-${cleanNum.slice(10, 12)}-${cleanNum.slice(12)}`;
  }
  return cleanNum || 'พร้อมเพย์';
}
