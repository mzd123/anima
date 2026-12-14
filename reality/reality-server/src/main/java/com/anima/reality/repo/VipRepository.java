package com.anima.reality.repo;

import com.anima.reality.api.dto.VipActiveDTO;
import com.anima.reality.api.dto.VipEquityDTO;
import com.anima.reality.api.dto.VipSkuDTO;
import com.anima.reality.mapper.VipDriverActiveMapper;
import com.anima.reality.mapper.VipOrderMapper;
import com.anima.reality.mapper.VipSkuMapper;
import com.anima.reality.repo.model.VipActiveRow;
import com.anima.reality.repo.model.VipOrderRow;
import com.anima.reality.repo.model.VipSkuRow;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.Collections;
import java.util.List;
import java.util.Optional;

@Repository
public class VipRepository {

    private final VipSkuMapper vipSkuMapper;
    private final VipOrderMapper vipOrderMapper;
    private final VipDriverActiveMapper vipDriverActiveMapper;
    private final ObjectMapper objectMapper;

    public VipRepository(VipSkuMapper vipSkuMapper,
                         VipOrderMapper vipOrderMapper,
                         VipDriverActiveMapper vipDriverActiveMapper,
                         ObjectMapper objectMapper) {
        this.vipSkuMapper = vipSkuMapper;
        this.vipOrderMapper = vipOrderMapper;
        this.vipDriverActiveMapper = vipDriverActiveMapper;
        this.objectMapper = objectMapper;
    }

    public List<VipSkuDTO> listOnSaleSkus() {
        return vipSkuMapper.listOnSale().stream().map(this::toSkuDto).toList();
    }

    public Optional<VipSkuDTO> findSkuById(String skuId) {
        VipSkuRow row = vipSkuMapper.findOnSaleById(skuId);
        return Optional.ofNullable(row).map(this::toSkuDto);
    }

    public Optional<VipActiveDTO> findActiveVip(long driverNo) {
        VipActiveRow row = vipDriverActiveMapper.findActive(driverNo);
        return Optional.ofNullable(row).map(this::toActiveDto);
    }

    public void insertOrder(String orderId, long driverNo, VipSkuDTO sku, BigDecimal price) {
        vipOrderMapper.insertCreated(
                orderId,
                driverNo,
                sku.getSkuId(),
                sku.getSpuNo(),
                sku.getApplyOrderToken(),
                sku.getName(),
                sku.getCardType(),
                price);
    }

    public Optional<VipOrderRow> findOrder(String orderId) {
        return Optional.ofNullable(vipOrderMapper.findById(orderId));
    }

    public int markPaid(String orderId, String cardNo) {
        return vipOrderMapper.markPaid(orderId, cardNo);
    }

    public void upsertActiveVip(long driverNo, int cardType, String cardNo, String orderId,
                                LocalDateTime expireTime, BigDecimal minAddIncome) {
        vipDriverActiveMapper.upsert(driverNo, cardType, cardNo, orderId, expireTime, minAddIncome);
    }

    private VipSkuDTO toSkuDto(VipSkuRow row) {
        VipSkuDTO sku = new VipSkuDTO();
        sku.setSkuId(row.getSkuId());
        sku.setSpuNo(row.getSpuNo());
        sku.setSpuType(row.getSpuType());
        sku.setName(row.getName());
        sku.setCardType(row.getCardType());
        String selling = VipSkuDTO.money(row.getSellingPrice());
        sku.setSellingPrice(selling);
        sku.setPrice(selling);
        sku.setCrossedPrice(VipSkuDTO.money(row.getCrossedPrice()));
        sku.setMinAddIncome(VipSkuDTO.money(row.getMinAddIncome()));
        sku.setApplyOrderToken(row.getApplyOrderToken());
        sku.setFirstBuyFlag(row.getFirstBuyFlag());
        sku.setStockQuantity(row.getStockQuantity());
        sku.setCornerMark(row.getCornerMark() == null ? "" : row.getCornerMark());
        sku.setEquities(parseEquities(row.getEquitiesJson()));
        return sku;
    }

    private VipActiveDTO toActiveDto(VipActiveRow row) {
        VipActiveDTO a = new VipActiveDTO();
        int cardType = row.getCardType() == null ? 0 : row.getCardType();
        a.setCardType(cardType);
        a.setCardTypeLabel(cardType + "天卡");
        a.setCardNo(row.getCardNo());
        if (row.getExpireTime() != null) {
            a.setExpireTime(row.getExpireTime().atZone(ZoneId.systemDefault()).toInstant().toEpochMilli());
        }
        a.setMinAddIncome(VipSkuDTO.money(row.getMinAddIncome()));
        a.setMaxAddIncome(VipSkuDTO.money(row.getMaxAddIncome()));
        a.setTotalIncome(VipSkuDTO.money(row.getTotalIncome()));
        return a;
    }

    private List<VipEquityDTO> parseEquities(String json) {
        if (json == null || json.isBlank()) {
            return Collections.emptyList();
        }
        try {
            return objectMapper.readValue(json, new TypeReference<>() {
            });
        } catch (Exception e) {
            return Collections.emptyList();
        }
    }
}
